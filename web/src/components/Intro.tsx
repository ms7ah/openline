import { useState } from "react";

const KEY = "openline:intro-done";

/** Three lines for a first-time visitor; dismissed for good with ×. */
export function Intro() {
  const [open, setOpen] = useState(() => {
    try {
      return !localStorage.getItem(KEY);
    } catch {
      return true;
    }
  });
  if (!open) return null;
  const close = () => {
    setOpen(false);
    try {
      localStorage.setItem(KEY, "1");
    } catch {
      /* private mode: show it again next time */
    }
  };
  return (
    <aside className="intro" aria-label="How to read this">
      <ol>
        <li>
          <b>The line.</b> Jobs flow left to right through the stations; the small chips between them are buffers
          (how many jobs can wait).
        </li>
        <li>
          <b>The run.</b> OpenLine simulates the line many times with random process times and reports each result
          with a 95% confidence interval.
        </li>
        <li>
          <b>The bottleneck</b> (red) is the station that limits output. Press <b>+1 machine</b> on its tile below to
          see what a second machine buys, side by side with today.
        </li>
      </ol>
      <button className="close" aria-label="Dismiss the introduction" onClick={close}>
        ×
      </button>
    </aside>
  );
}
