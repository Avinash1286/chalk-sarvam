import math

import pytest

from chalk.alignment import align, label_onset


def observation(text, start, end):
    return {"text": text, "start": start, "end": end}


def timed(text):
    return [observation(word, i * 0.5, i * 0.5 + 0.4) for i, word in enumerate(text.split())]


def test_painted_labels_follow_their_own_spoken_occurrence():
    phrases = ["DNA.", "Now follow the D N A strand."]
    track = align(" ".join(phrases), timed("DNA Now follow the DNA strand"), 96000, phrases)
    second = track["cues"][1]
    label = label_onset("DNA", second, track["words"])
    assert label == {"text": "DNA", "start_sample": 48000, "source": "split"}
    fallback = label_onset("A–T", second, track["words"])
    assert fallback == {"text": "A–T", "start_sample": 12000, "source": "phrase"}


def test_cues_preserve_pauses_repeated_words_and_script_spelling():
    phrases = ["Look, look!", "Now look."]
    heard = timed("look look um NOW look")
    result = align(" ".join(phrases), heard, 72_000, phrases)
    assert result["sample_rate"] == 24_000
    assert result["coverage"] == 1
    assert result["cues"] == [
        {"phrase": "Look, look!", "start_sample": 0, "end_sample": 21_600},
        {"phrase": "Now look.", "start_sample": 36_000, "end_sample": 57_600},
    ]
    assert [word["text"] for word in result["words"]] == ["Look,", "look!", "Now", "look."]
    assert [word["start_sample"] for word in result["words"]] == [0, 12000, 36000, 48000]
    assert all(word["source"] == "saaras" for word in result["words"])


@pytest.mark.parametrize(
    ("script", "transcript"),
    [
        ("You’re drawing DNA.", "you are drawing D N A"),
        ("We’re here.", "we ’re here"),
        ("Can’t we add 42?", "can not we add forty two"),
        ("It costs 5.6%.", "it costs five point six percent"),
        ("Read 1,00,000.", "read 100000"),
        ("Mass १.५kg.", "mass 1.5kg"),
        ("Café, नमस्ते!", "cafe\u0301 नमस्ते।"),
        ("The neuron signals.", "the neurons signal"),
        ("Draw a white-board.", "draw a whiteboard"),
    ],
)
def test_normalization_uses_original_text(script, transcript):
    heard = timed(transcript)
    result = align(script, heard, 120_000, [script])
    assert result["coverage"] == 1
    assert [word["text"] for word in result["words"]] == script.split()
    assert result["words"][-1]["end_sample"] == round(heard[-1]["end"] * 24_000)


@pytest.mark.parametrize(
    ("spoken", "observed"),
    [
        ("first", "1st"),
        ("second", "2nd"),
        ("third", "3rd"),
        ("fifth", "5th"),
        ("eighth", "8th"),
        ("ninth", "9th"),
        ("eleventh", "11th"),
        ("twelfth", "12th"),
        ("twentieth", "20th"),
        ("twenty-first", "21st"),
        ("one-hundredth", "100th."),
        ("one-hundred-eleventh", "111th"),
        ("one-thousandth", "1,000th"),
    ],
)
def test_numbered_observations_anchor_the_spoken_ordinal(spoken, observed):
    phrases = ["Find the", f"{spoken} mark."]
    track = align(" ".join(phrases), timed(f"Find the {observed} mark"), 120_000, phrases)
    cue = track["cues"][1]
    assert track["coverage"] == 1
    assert cue["start_sample"] == 24_000
    assert label_onset(spoken, cue, track["words"]) == {
        "text": spoken,
        "start_sample": 24_000,
        "source": "saaras",
    }


@pytest.mark.parametrize(
    ("script", "transcript", "label"),
    [
        ("उत्तर है ५।", "उत्तर है 5", "५"),
        ("संख्या आहे ५॥", "संख्या आहे 5", "५"),
        ("উত্তর হল ৫।", "উত্তর হল 5", "৫"),
        ("விடை எண் ௫.", "விடை எண் 5", "௫"),
        ("సమాధానం సంఖ్య ౫.", "సమాధానం సంఖ్య 5", "౫"),
    ],
)
def test_native_digits_with_sentence_punctuation_keep_spoken_onset(script, transcript, label):
    track = align(script, timed(transcript), 48_000, [script])
    assert track["coverage"] == 1
    assert [w["text"] for w in track["words"]] == script.split()
    assert label_onset(label, track["cues"][0], track["words"]) == {
        "text": label,
        "start_sample": 24_000,
        "source": "saaras",
    }


@pytest.mark.parametrize(
    ("script", "observed"),
    [
        ("80", "8"),
        ("eight", "eighty"),
        ("8th", "8"),
        ("100mg", "101mg"),
        ("1.5kg", "15kg"),
        ("-25°C", "25°C"),
        ("५वाँ", "6वाँ"),
        ("11st", "eleventh"),
    ],
)
def test_distinct_quantities_cannot_share_a_fuzzy_anchor(script, observed):
    text = f"See {script} here."
    track = align(text, timed(f"See {observed} here"), 48_000, [text])
    assert track["coverage"] == 2 / 3
    assert track["words"][1]["source"] == "interpolated"
    assert label_onset(observed, track["cues"][0], track["words"])["source"] == "phrase"


@pytest.mark.parametrize("native", ["५वाँ", "५वा", "৫ম", "௫வது", "౫వది"])
def test_ordinal_suffixes_survive_a_change_of_digit_script(native):
    transcript = "5" + native[1:]
    track = align(native, timed(transcript), 24_000, [native])
    assert track["words"][0]["text"] == native
    assert label_onset(transcript, track["cues"][0], track["words"])["source"] == "saaras"


@pytest.mark.parametrize(
    ("text", "label", "onset"),
    [
        ("Wait one second then find the 2nd mark.", "2nd", 72_000),
        ("Move in, let the inlet fill.", "inlet", 48_000),
        ("See D N A before DNA repeats.", "DNA", 12_000),
        ("Notice the white-board before the whiteboard folds.", "whiteboard", 24_000),
    ],
)
def test_label_uses_first_name_without_merging_unrelated_words(text, label, onset):
    track = align(text, timed(text), 96_000, [text])
    assert label_onset(label, track["cues"][0], track["words"])["start_sample"] == onset


def test_a_coordinate_pair_cannot_trigger_an_unrelated_number_label():
    text = "Plot (1,2) here."
    track = align(text, timed(text), 48_000, [text])
    cue = track["cues"][0]
    assert label_onset("12", cue, track["words"])["source"] == "phrase"
    assert label_onset("(1,2)", cue, track["words"])["start_sample"] == 12_000


def test_ordinal_observation_split_preserves_the_phrase_boundary():
    phrases = ["Find the", "twenty first mark."]
    track = align(" ".join(phrases), timed("Find the 21st mark"), 48_000, phrases)
    assert [w["source"] for w in track["words"]] == ["saaras", "saaras", "split", "split", "saaras"]
    assert track["cues"][1]["start_sample"] == 24_000
    assert track["words"][3]["end_sample"] == 33_600


def test_split_observation_can_cross_a_phrase_boundary():
    result = align(
        "Use twenty two dots.", timed("use 22 dots"), 48_000, ["Use twenty", "two dots."]
    )
    assert result["coverage"] == 1
    words = result["words"]
    assert [w["source"] for w in words] == ["saaras", "split", "split", "saaras"]
    assert words[1]["start_sample"] == 12000
    assert words[1]["end_sample"] == words[2]["start_sample"]
    assert words[2]["end_sample"] == 21600
    assert result["cues"][1]["start_sample"] == words[2]["start_sample"]


def test_nulls_and_deletions_are_interpolated_between_known_samples():
    heard = [
        observation("Turn", 0.1, 0.3),
        observation("the", None, None),
        observation("knob", 1.0, 1.4),
        observation("slowly", 1.7, 2.0),
    ]
    phrases = ["Turn the red knob", "slowly."]
    result = align(" ".join(phrases), heard, 48_000, phrases)
    assert result["coverage"] == 3 / 5
    first, second = result["words"][1:3]
    assert first["source"] == second["source"] == "interpolated"
    assert first["start_sample"] == 7200
    assert first["end_sample"] == second["start_sample"] == 15600
    assert second["end_sample"] == 24000
    assert result["cues"][0]["end_sample"] == 33600
    assert result["cues"][1]["start_sample"] == 40800


def test_immediately_adjacent_words_make_room_for_omitted_audio():
    phrases = ["Turn", "red", "now"]
    heard = [observation("turn", 0, 0.6), observation("now", 0.6, 1.0)]
    result = align(" ".join(phrases), heard, 24_000, phrases)
    assert result["cues"][1] == {"phrase": "red", "start_sample": 7200, "end_sample": 14400}
    assert result["words"][1]["source"] == "interpolated"


def test_duplicate_recognition_prefers_a_real_time():
    heard = [observation("turn", None, None), observation("turn", 0.2, 0.9)]
    result = align("Turn.", heard, 24_000, ["Turn."])
    assert result["words"][0]["start_sample"] == 4800
    assert result["coverage"] == 1


def test_leading_trailing_gaps_and_overlap_keep_valid_intervals():
    script = "Begin by drawing a dot here"
    heard = [
        observation("by", 0.1, 0.4),
        observation("drawing", 0.3, 0.5),
        observation("a", 0.6, 0.65),
        observation("dot", 0.7, 1.1),
    ]
    result = align(script, heard, 24_000, [script])
    words = result["words"]
    assert words[0]["start_sample"] == 0
    assert words[-1]["end_sample"] == 24_000
    assert words[1]["end_sample"] == words[2]["start_sample"] == 7200
    assert all(0 <= w["start_sample"] < w["end_sample"] <= 24_000 for w in words)
    assert all(
        left["end_sample"] <= right["start_sample"]
        for left, right in zip(words, words[1:], strict=False)
    )


@pytest.mark.parametrize(
    "heard",
    [
        [],
        None,
        [observation("Draw", None, None)],
        timed("the weather looks good today"),
        timed("draw the curve today before we make our next topic"),
        [observation("Draw", math.inf, 1.5)],
        [observation("Draw", 2, 1)],
        [{"text": 123}],
    ],
)
def test_rejects_unusable_timing_without_disclosing_script(heard):
    with pytest.raises(ValueError) as caught:
        align("Draw the curve", heard, 48_000, ["Draw the curve"])
    assert "Draw" not in str(caught.value)


@pytest.mark.parametrize("phrases", [[], ["A", ""], ["A"], ["A", "—", "B"]])
def test_requires_exact_spoken_beats(phrases):
    with pytest.raises(ValueError):
        align("A — B", timed("a b"), 24000, phrases)
