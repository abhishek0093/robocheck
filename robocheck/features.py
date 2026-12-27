"""Per-step video features from a frozen V-JEPA 2.1 encoder, cached in features/<video_id>.vjepa21-vitl.npy.

Step t covers frames [4t, 4t+4). Every 2nd frame is decoded at 256x256 (the whole frame, squeezed, so nothing
at the edges is cropped away). Each 16-frame clip gives 8 steps, one per 2-frame tubelet, averaged over space.
The original video is read in place, never copied. torch is imported only when features are extracted.
"""
import functools
import json
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np

from . import library
from .video import seek_args

ENCODER = "vjepa21-vitl"
REPO = "facebookresearch/vjepa2:204698b45b3712590f06245fbfba32d3be539812"  # pinned: torch.hub runs this code
ENTRY = "vjepa2_1_vit_large_384"
# The hub entry downloads from a test server (localhost:8300) at this commit, so the weights come from here.
WEIGHTS = "https://dl.fbaipublicfiles.com/vjepa2/vjepa2_1_vitl_dist_vitG_384.pt"
WEIGHTS_SHA256 = "7ea9b7cb4a75d10644a8a8d42cff9e177b10dca8f02173f0eaf2b0bed82838c6"
WEIGHTS_BYTES = 5_151_198_524
SIZE = 256
SAMPLE_EVERY = 2  # decode every 2nd frame
CLIP = 16  # decoded frames per encoder clip
TUBELET = 2  # decoded frames per encoder token in time
FRAMES_PER_STEP = SAMPLE_EVERY * TUBELET
DIM = 1024  # numbers per step
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)  # ImageNet, as V-JEPA was trained
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


def n_steps(num_frames: int) -> int:
    return -(-num_frames // FRAMES_PER_STEP)


def device():
    import torch

    if torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cuda" if torch.cuda.is_available() else "cpu")


def weights_path() -> Path:
    """Where torch.hub keeps the encoder's weights. Worked out without torch, so the app can say whether they are there."""
    cache = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(os.environ.get("TORCH_HOME") or Path(cache) / "torch") / "hub" / "checkpoints" / WEIGHTS.rsplit("/", 1)[1]


def fetch_weights() -> Path:
    """The weights file, downloaded on first use: disk space is checked before, and the checksum before the file gets
    its name, so a cut-off or changed download is never used."""
    path = weights_path()
    if path.exists():
        return path
    import torch

    path.parent.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(path.parent).free
    if free < WEIGHTS_BYTES * 1.1:
        raise OSError(f"the video model needs {WEIGHTS_BYTES * 1.1 / 1e9:.1f} GB of free disk space and {free / 1e9:.1f} "
                      "GB is free; make room, then try again")
    torch.hub.download_url_to_file(WEIGHTS, str(path), hash_prefix=WEIGHTS_SHA256)
    return path


@functools.cache
def encoder():
    """The frozen encoder on the best device, loaded once per process."""
    import torch

    weights = fetch_weights()
    model, _ = torch.hub.load(REPO, ENTRY, pretrained=False, trust_repo=True)
    state = torch.load(weights, map_location="cpu", weights_only=True)["ema_encoder"]
    model.load_state_dict({k.replace("module.", "").replace("backbone.", ""): v for k, v in state.items()})
    return model.eval().to(device())


def decoded_frames(src: Path, start_frame: int, num_frames: int, fps: float):
    """Every SAMPLE_EVERY-th frame of frames [start_frame, start_frame + num_frames) of src, counted from start_frame,
    as SIZE x SIZE x 3 uint8 arrays. The seek lands half a frame early and ffmpeg's exact input seek drops every frame
    before it, so the first frame is start_frame itself; only that range is decoded from a packed file."""
    cmd = ["ffmpeg", "-v", "error", *seek_args(start_frame, fps), "-i", str(src),
           "-vf", f"select=lt(n\\,{num_frames})*not(mod(n\\,{SAMPLE_EVERY})),scale={SIZE}:{SIZE}",
           "-frames:v", str(-(-num_frames // SAMPLE_EVERY)),
           "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    size = SIZE * SIZE * 3
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        while chunk := proc.stdout.read(size):
            if len(chunk) != size:
                raise ValueError(f"{src.name}: ffmpeg ended mid-frame")
            yield np.frombuffer(chunk, np.uint8).reshape(SIZE, SIZE, 3)
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, cmd)


def extract(src: Path, start_frame: int, num_frames: int, fps: float) -> np.ndarray:
    """[n_steps(num_frames), D] float16 features of frames [start_frame, start_frame + num_frames) of src, printing progress (about 0.8 s per clip on an M1 Pro)."""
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

    for frame in decoded_frames(src, start_frame, num_frames, fps):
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


def load_or_extract(root: Path, video_id: str) -> np.ndarray:
    """The cached features of an episode, extracting them first if they are missing. A cache made from other frames
    than the episode record names now is refused, so features never silently describe another episode."""
    record = library.read_record(root, video_id)
    if record is None:
        raise FileNotFoundError(f"no episode record {library.EPISODES}/{video_id}.json; import the episode first")
    num_frames = record.num_frames
    path = root / "features" / f"{video_id}.{ENCODER}.npy"
    source = {"file": record.file, "start_frame": record.start_frame, "num_frames": num_frames}
    if path.exists():
        feats = np.load(path)
        sidecar = path.with_suffix(".json")
        made = json.loads(sidecar.read_text()) if sidecar.exists() else {}
        made = {k: made.get(k) for k in source}
        if len(feats) != n_steps(num_frames) or made != source:
            raise ValueError(f"features/{path.name} ({len(feats)} steps of {made}) was not made from the episode's "
                             f"frames {source}; delete it to extract again")
        return feats
    src = root / record.file
    if not src.exists():
        raise FileNotFoundError(f"{record.file} is missing; features come from the original video")
    feats = extract(src, record.start_frame, num_frames, record.fps)
    path.parent.mkdir(exist_ok=True)
    # The sidecar first: features with no sidecar are refused, a sidecar with no features is extracted again.
    path.with_suffix(".json").write_text(json.dumps({
        "encoder": ENCODER, "repo": REPO, "weights": WEIGHTS, "size": SIZE, "frames_per_step": FRAMES_PER_STEP,
        **source, "fps": record.fps, "steps": len(feats)}, indent=1))
    tmp = path.with_name(f".{path.stem}.tmp.npy")
    np.save(tmp, feats)
    tmp.replace(path)
    return feats
