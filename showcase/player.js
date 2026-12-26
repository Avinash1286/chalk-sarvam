const lesson = document.querySelector("#lesson");
const play = document.querySelector("#play");
const transcript = document.querySelector("#transcript");

function updateButton() {
  play.classList.toggle("playing", !lesson.paused);
  play.querySelector("span").textContent = lesson.ended
    ? "Replay lesson"
    : lesson.paused ? "Play lesson" : "Pause lesson";
}

play.addEventListener("click", async () => {
  if (lesson.paused) {
    try {
      await lesson.play();
    } catch {
      lesson.focus();
    }
  } else {
    lesson.pause();
  }
});
for (const event of ["play", "pause", "ended", "error"]) {
  lesson.addEventListener(event, updateButton);
}
play.hidden = false;

const read = document.querySelector("#read");
function toggleTranscript(open) {
  transcript.hidden = !open;
  read.setAttribute("aria-expanded", String(open));
  read.textContent = open ? "Hide transcript" : "Read transcript";
}
read.addEventListener("click", () => toggleTranscript(transcript.hidden));
toggleTranscript(location.hash === "#transcript");
read.hidden = false;
