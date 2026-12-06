"""Renderer for short modes (text-based layouts)."""
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1920
FPS = 30

def get_font(size):
    try:
        return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", size)
    except IOError:
        try:
            return ImageFont.truetype("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", size)
        except IOError:
            return ImageFont.load_default()

def draw_centered_text(draw, text, font, y, color="white", max_width=900):
    words = text.split()
    lines = []
    current_line = ""
    for word in words:
        test_line = current_line + " " + word if current_line else word
        bbox = draw.textbbox((0, 0), test_line, font=font)
        if bbox[2] - bbox[0] <= max_width:
            current_line = test_line
        else:
            lines.append(current_line)
            current_line = word
    if current_line:
        lines.append(current_line)

    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        w = bbox[2] - bbox[0]
        draw.text(((W - w) / 2, y), line, font=font, fill=color)
        y += (bbox[3] - bbox[1]) + 20

def render_short_video(timeline, items, mode, theme, out_path, audio_path=None):
    print(f"[render] Rendering {mode} video: {timeline.total:.1f}s")
    total_frames = int(timeline.total * FPS)
    
    cmd = [
        "ffmpeg", "-y", "-f", "rawvideo", "-vcodec", "rawvideo", "-s", f"{W}x{H}", 
        "-pix_fmt", "rgb24", "-r", str(FPS), "-i", "-",
    ]
    if audio_path and Path(audio_path).exists():
        cmd.extend(["-i", str(audio_path), "-c:a", "aac", "-shortest"])
    
    cmd.extend(["-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p", str(out_path)])
    
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    
    font_large = get_font(80)
    font_medium = get_font(60)
    font_small = get_font(40)

    for f in range(total_frames):
        t = f / FPS
        current_ev = None
        for ev in timeline.events:
            if ev.start <= t < ev.end:
                current_ev = ev
                break
        
        img = Image.new("RGB", (W, H), (20, 20, 28))  # Deep dark blue background
        d = ImageDraw.Draw(img)
        
        if current_ev:
            if mode == "grammar_quiz":
                draw_centered_text(d, "QUESTION:", font_small, 200, color="#00FFCC")
                draw_centered_text(d, current_ev.text, font_large, 300, color="white")
                # Options drawing (mock)
                d.rectangle([100, 800, 980, 1000], outline="white", width=4)
                draw_centered_text(d, "Option A", font_medium, 850, color="white")
                
            elif mode == "fix_mistake":
                if current_ev.key == "wrong":
                    d.rectangle([100, 400, 980, 800], fill="#330000", outline="red", width=4)
                    draw_centered_text(d, current_ev.text, font_large, 500, color="#FF8888")
                else:
                    d.rectangle([100, 400, 980, 800], fill="#003300", outline="green", width=4)
                    draw_centered_text(d, current_ev.text, font_large, 500, color="#88FF88")
                draw_centered_text(d, "FIX THE MISTAKE", font_medium, 200, color="white")

            elif mode == "dialogue":
                # Chat bubbles (left/right)
                if current_ev.key.startswith("turn0") or current_ev.key.startswith("turn2"):
                    d.rectangle([100, 600, 800, 900], fill="#2A2A35", outline="#555", width=2)
                    draw_centered_text(d, current_ev.text, font_medium, 650, color="white")
                else:
                    d.rectangle([280, 1000, 980, 1300], fill="#0055AA", outline="#0088FF", width=2)
                    draw_centered_text(d, current_ev.text, font_medium, 1050, color="white")

            else: # phrasal_verbs, prepositions
                draw_centered_text(d, current_ev.text, font_large, 800, color="white")
                
        proc.stdin.write(img.tobytes())
        
    proc.stdin.close()
    proc.wait()
    print("[render] Video frame generation done.")
