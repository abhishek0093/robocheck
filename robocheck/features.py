"""Per-step video features from a frozen V-JEPA 2.1 encoder, cached in features/<video_id>.vjepa21-vitl.npy.

Step t covers frames [4t, 4t+4). Every 2nd frame is decoded at 256x256 (the whole frame, squeezed, so nothing
at the edges is cropped away). Each 16-frame clip gives 8 steps, one per 2-frame tubelet, averaged over space.
The original video is read in place, never copied. torch is imported only when features are extracted.
"""
import functools
import json
import subprocess
from pathlib import Path

import numpy as np

ENCODER = "vjepa21-vitl"
REPO = "facebookresearch/vjepa2:204698b45b3712590f06245fbfba32d3be539812"  # pinned: torch.hub runs this code
ENTRY = "vjepa2_1_vit_large_384"
# The hub entry downloads from a test server (localhost:8300) at this commit, so the weights come from here.
WEIGHTS = "https://dl.fbaipublicfiles.com/vjepa2/vjepa2_1_vitl_dist_vitG_384.pt"
SIZE = 256
SAMPLE_EVERY = 2  # decode every 2nd frame
CLIP = 16  # decoded frames per encoder clip
TUBELET = 2  # decoded frames per encoder token in time
FRAMES_PER_STEP = SAMPLE_EVERY * TUBELET
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)  # ImageNet, as V-JEPA was trained
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


def n_steps(num_frames: int) -> int:
    return -(-num_frames // FRAMES_PER_STEP)


def device():
    import torch

    if torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cuda" if torch.cuda.is_available() else "cpu")


@functools.cache
def encoder():
    """The frozen encoder on the best device, loaded once per process (weights cached by torch.hub)."""
    import torch

    model, _ = torch.hub.load(REPO, ENTRY, pretrained=False, trust_repo=True)
    state = torch.hub.load_state_dict_from_url(WEIGHTS, map_location="cpu", weights_only=True)["ema_encoder"]
    model.load_state_dict({k.replace("module.", "").replace("backbone.", ""): v for k, v in state.items()})
    return model.eval().to(device())


def decoded_frames(src: Path):
    """Every SAMPLE_EVERY-th frame of src, by frame index, as SIZE x SIZE x 3 uint8 arrays."""
    cmd = ["ffmpeg", "-v", "error", "-i", str(src),
           "-vf", f"select=not(mod(n\\,{SAMPLE_EVERY})),scale={SIZE}:{SIZE}",
           "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    size = SIZE * SIZE * 3
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        while chunk := proc.stdout.read(size):
            if len(chunk) != size:
                raise ValueError(f"{src.name}: ffmpeg ended mid-frame")
            yield np.frombuffer(chunk, np.uint8).reshape(SIZE, SIZE, 3)
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, cmd)


def extract(src: Path, num_frames: int) -> np.ndarray:
    """[n_steps(num_frames), D] float16 features of src, printing progress (about 0.8 s per clip on an M1 Pro)."""
    import torch

    model = encoder()
    expected = -(-num_frames // SAMPLE_EVERY)
    clips = -(-expected // CLIP)
    out, clip, decoded = [], [], 0

    def run(frames):
        x = (np.stack(frames).astype(np.float32) / 255 - MEAN) / STD  # [T, H, W, C]
        x = torch.from_numpy(x).permute(3, 0, 1, 2)[None].to(device())  # [1, C, T, H, W]
        with torch.inference_mode():
            tokens = model(x)  # [1, T/TUBELET * H/16 * W/16, D], time-major
        grid = tokens.reshape(CLIP // TUBELET, SIZE // 16, SIZE // 16, -1)
        out.append(grid.mean(dim=(1, 2)).cpu().numpy())
        if len(out) % 100 == 0 or len(out) == clips:
            print(f"{src.stem}: features {len(out)}/{clips} clips", flush=True)

    for frame in decoded_frames(src):
        clip.append(frame)
        decoded += 1
        if len(clip) == CLIP:
            run(clip)
            clip = []
    if decoded != expected:
        raise ValueError(f"{src.name}: decoded {decoded} frames, expected {expected} "
                         f"(every {SAMPLE_EVERY}nd of {num_frames}); run make frames to check its frame count")
    if clip:  # pad the last clip with its last frame; the padded steps are cut below
        run(clip + [clip[-1]] * (CLIP - len(clip)))
    return np.concatenate(out)[:n_steps(num_frames)].astype(np.float16)


def load_or_extract(root: Path, video_id: str, num_frames: int) -> np.ndarray:
    """The cached features of a video, extracting them first if they are missing."""
    path = root / "features" / f"{video_id}.{ENCODER}.npy"
    if path.exists():
        feats = np.load(path)
        if len(feats) != n_steps(num_frames):
            raise ValueError(f"features/{path.name} has {len(feats)} steps, not {n_steps(num_frames)} for "
                             f"{num_frames} frames; delete it to extract again")
        return feats
    src = root / "egocentric_sample" / f"{video_id}.mp4"
    if not src.exists():
        raise FileNotFoundError(f"egocentric_sample/{src.name} is missing; features come from the original video")
    feats = extract(src, num_frames)
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_name(f".{path.stem}.tmp.npy")
    np.save(tmp, feats)
    tmp.replace(path)
    path.with_suffix(".json").write_text(json.dumps({
        "encoder": ENCODER, "repo": REPO, "weights": WEIGHTS, "size": SIZE,
        "frames_per_step": FRAMES_PER_STEP, "num_frames": num_frames, "steps": len(feats)}, indent=1))
    return feats
