// Frame and time math. Proxies are constant frame rate from 0 (checked at proxy time, eng D10/D12),
// so frame i covers [i/fps, (i+1)/fps).

/** The frame shown at media time t (seconds). The epsilon absorbs float error such as 0.1 * 30. */
export function frameAt(t: number, fps: number): number {
  return Math.max(0, Math.floor(t * fps + 1e-6));
}

/** Seek target for a frame: its middle, so rounding in the player never shows the previous frame. */
export function timeOf(frame: number, fps: number): number {
  return (frame + 0.5) / fps;
}

/** Segment playback range in seconds: 1.0 s before to 0.5 s after, clamped to the video (design D13). */
export function playRange(startFrame: number, endFrame: number, fps: number, numFrames: number) {
  return {
    from: Math.max(0, startFrame / fps - 1),
    to: Math.min(numFrames / fps, endFrame / fps + 0.5),
  };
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
