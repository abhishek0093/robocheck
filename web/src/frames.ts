// Frame and time math. Video files are constant frame rate from 0 (checked when the episode is imported, eng D12), so
// file frame i covers [i/fps, (i+1)/fps). An episode starts at file frame start (a packed LeRobot file holds many
// episodes): episode frame f is file frame start + f.

/** The frame shown at media time t (seconds). The tolerance absorbs float error such as 0.1 * 30 and the player's
 *  frame times, which requestVideoFrameCallback rounds to whole microseconds (up to 1.5e-5 of a frame at 30 fps). */
export function frameAt(t: number, fps: number, start = 0): number {
  return Math.max(0, Math.floor(t * fps + 1e-3) - start);
}

/** Seek target for a frame: its middle, so rounding in the player never shows the previous frame. */
export function timeOf(frame: number, fps: number, start = 0): number {
  return (start + frame + 0.5) / fps;
}

/** Segment playback in seconds: exactly the segment, from its first frame to its last (the end is exclusive), so
 *  playback starts the moment the step starts and pauses on the step's own last frame (2026-10-11, replacing the
 *  1 s lead-in and 0.5 s run-on of design D13, which made a new step look like it began inside the previous one). */
export function playRange(startFrame: number, endFrame: number, fps: number, start = 0) {
  return { from: timeOf(startFrame, fps, start), to: timeOf(endFrame - 1, fps, start) };
}

/** "00:04:56.03" split into the dimmed leading zeros and the rest (DESIGN.md: dim, never remove). */
export function timecode(frame: number, fps: number): { lead: string; rest: string } {
  const centis = Math.floor((frame / fps) * 100 + 1e-6);
  const h = Math.floor(centis / 360000);
  const m = Math.floor((centis % 360000) / 6000);
  const s = Math.floor((centis % 6000) / 100);
  const c = centis % 100;
  const pad = (n: number) => String(n).padStart(2, "0");
  const full = `${pad(h)}:${pad(m)}:${pad(s)}.${pad(c)}`;
  const leadLength = full.length - full.replace(/^[0:]+/, "").length;
  // Keep at least the last digit of the seconds visible: 00:00:00.40 dims "00:00:0" only.
  const keep = full.indexOf(".") - 1;
  const cut = Math.min(leadLength, keep);
  return { lead: full.slice(0, cut), rest: full.slice(cut) };
}

export function formatFrame(frame: number): string {
  return frame.toLocaleString("en-US");
}
