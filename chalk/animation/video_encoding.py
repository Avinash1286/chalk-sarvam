"""In-process PyAV encoder for the validated scene schedule."""

from fractions import Fraction
from pathlib import Path


def encode_stream_frames(
    output, frames, fps, gop, threads, bitrate, preset, *, on_opening=None, opening_gops=1
):
    """Send one YUV picture per distinct reveal to libx264, with every original timestamp.

    A None entry holds the previous picture. PyAV owns the converted planes, so
    changes to the renderer's RGB scratch buffer cannot alter queued pictures.
    """
    import av

    with av.open(str(output), mode="w") as container:
        stream = container.add_stream("libx264", rate=fps)
        codec = stream.codec_context
        codec.pix_fmt = "yuv420p"
        codec.bit_rate = bitrate
        codec.gop_size = gop
        codec.thread_count = threads
        codec.options = {"preset": preset, "bf": "0", "keyint_min": str(gop), "sc_threshold": "0"}
        converter = av.video.reformatter.VideoReformatter()
        time_base = Fraction(1, fps)
        opening = []

        def mux(packet):
            # Only the first scene needs early GOPs. Clone compressed bytes
            # before mux changes packet timestamps. Never flush or restart x264.
            nonlocal on_opening
            if on_opening is not None:
                opening.append(
                    (
                        bytes(packet),
                        packet.pts,
                        packet.dts,
                        packet.duration,
                        packet.time_base,
                        packet.is_keyframe,
                    )
                )
                if len(opening) % gop == 0:
                    number = len(opening) // gop
                    path = Path(output).with_suffix(f".opening-{number}.mp4")
                    with av.open(str(path), mode="w") as prefix:
                        video = prefix.add_stream_from_template(stream, opaque=True)
                        for data, pts, dts, duration, base, key in opening:
                            part = av.Packet(data)
                            part.pts, part.dts, part.duration = pts, dts, duration
                            part.time_base, part.is_keyframe = base, key
                            part.stream = video
                            prefix.mux(part)
                    on_opening(path)
                    if number >= min(3, opening_gops):
                        opening.clear()
                        on_opening = None
            container.mux(packet)

        for index, rgb in enumerate(frames):
            if index == 0:
                codec.height, codec.width = rgb.shape[:2]
            if rgb is not None:
                source = av.VideoFrame.from_numpy_buffer(rgb, format="rgb24")
                picture = converter.reformat(source, format="yuv420p", interpolation="BICUBIC")
                picture.time_base = time_base
            picture.pts = index
            for packet in stream.encode(picture):
                mux(packet)
        for packet in stream.encode():
            mux(packet)
