"""Renderer for short modes (text-based layouts)."""
from pathlib import Path
from PIL import Image, ImageDraw
from . import draw, media, config as C

def render_short_video(timeline, items, mode, theme, out_path: str):
    print(f"[render] Rendering {mode} video: {len(timeline.events)} events, {timeline.total:.1f}s")
    
    # মক রেন্ডারিং (লজিক ডেমোনস্ট্রেশনের জন্য)
    # ভবিষ্যতে এখানে ফ্রেম-বাই-ফ্রেম PIL ড্রয়িং হবে
    W, H = C.W, C.H
    dummy_frame = Image.new("RGB", (W, H), (30, 30, 30))
    d = ImageDraw.Draw(dummy_frame)
    d.text((100, 100), f"SHORT MODE: {mode}", fill=(255, 255, 255))
    d.text((100, 200), f"Total Duration: {timeline.total:.1f}s", fill=(200, 200, 200))
    dummy_frame.save("/tmp/dummy_frame.jpg")
    
    # ffmpeg দিয়ে ডামি ভিডিও জেনারেট
    import subprocess
    cmd = [
        "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=black:s=1080x1920:d=1",
        "-vf", "drawtext=text='Short Mode Placeholder':x=(w-text_w)/2:y=(h-text_h)/2:fontcolor=white:fontsize=48",
        "-c:v", "libx264", out_path
    ]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
