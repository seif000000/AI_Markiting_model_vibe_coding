import os
import sys
import asyncio
import json
import imageio_ffmpeg
from moviepy import *
import whisper
import edge_tts
import google.generativeai as genai
from dotenv import load_dotenv
import requests

load_dotenv()

# ==========================================
# CRITICAL PATH HACK FOR WINDOWS COMPATIBILITY
# ==========================================
# Expose the project's root FFmpeg binary (copied from imageio-ffmpeg) to the entire system environment.
# This ensures that both MoviePy and OpenAI Whisper can find FFmpeg instantly without manual installation!
base_dir = os.path.dirname(os.path.abspath(__file__))
ffmpeg_exe = os.path.join(base_dir, "ffmpeg.exe")
os.environ["FFMPEG_BINARY"] = ffmpeg_exe
os.environ["PATH"] = base_dir + os.pathsep + os.path.join(base_dir, "venv", "Scripts") + os.pathsep + os.environ.get("PATH", "")

# Verify FFmpeg is programmatically found
import subprocess
try:
    subprocess.run(["ffmpeg", "-version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("FFmpeg is successfully bound programmatically!")
except Exception as e:
    print(f"Warning: programmatic FFmpeg binding failed: {e}")


api_key = os.getenv("GEMINI_API_KEY")
if api_key:
    genai.configure(api_key=api_key)

def clean_script_for_voiceover(script_content: str) -> str:
    """
    Uses Gemini to extract ONLY the spoken voiceover text from the script.
    It strips out all visual cues, camera directions, table headers, and SFX notes,
    leaving a clean, flowable text perfect for the Text-to-Speech engine.
    """
    if not api_key:
        return "برجاء التأكد من وجود الـ API Key لتوليد الصوت."
        
    prompt = f"""
    أنت مستخرج نصوص دقيق جداً ومحترف.
    لديك سكريبت فيديو تيك توك مكتوب بالعامية المصرية:
    {script_content}
    
    المطلوب:
    استخراج النص المسموع فقط (الكلام الذي ينطقه المذيع أو المعلق) بالعامية المصرية كما هو مكتوب بالظبط في السكريبت.
    
    شروط صارمة للغاية (عدم اتباعها سيؤدي لفشل النظام):
    1. خذ الكلمات العامية المصرية (مثل: بقالك، بتشتري، مش ذوقك، كدة، عشان، السايت، حيتان، للرف، خوارزمية) كما هي مكتوبة تماماً.
    2. ممنوع منعاً باتاً تحويل أي كلمة عامية إلى اللغة الفصحى! (مثال: لا تحول "بقالك" إلى "صار لك" ولا تحول "مش ذوقك" إلى "ليست من ذوقك" ولا تحول "بتشتري" إلى "تشتري").
    3. احذف أي نصوص توضيحية أخرى تماماً مثل (المشهد البصري، التوقيت، المؤثرات، الكاميرا، الـ Hook، الـ CTA، وأسماء الممثلين).
    4. لا تضف أي جمل ترحيبية أو تعليقات من عندك، أريد فقط النص المسموع الصافي متدفقاً كفقرة واحدة متصلة سهلة القراءة للـ TTS.
    """
    
    try:
        model = genai.GenerativeModel('gemini-flash-latest')
        response = model.generate_content(prompt)
        return response.text.strip()
    except Exception as e:
        return f"Error extracting voiceover: {str(e)}"

def generate_elevenlabs_tts(text: str, output_path: str, voice_id: str):
    """
    Generates premium realistic human audio using ElevenLabs REST API.
    """
    api_key = os.getenv("ELEVENLABS_API_KEY")
    if not api_key:
        raise ValueError("برجاء إضافة مفتاح ElevenLabs (ELEVENLABS_API_KEY) في ملف .env للحصول على الأصوات البشرية فائقة الواقعية!")
        
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
    headers = {
        "xi-api-key": api_key,
        "Content-Type": "application/json"
    }
    payload = {
        "text": text,
        "model_id": "eleven_multilingual_v2",
        "voice_settings": {
            "stability": 0.5,
            "similarity_boost": 0.75
        }
    }
    
    response = requests.post(url, json=payload, headers=headers)
    if response.status_code == 200:
        with open(output_path, "wb") as f:
            f.write(response.content)
    else:
        try:
            err_detail = response.json().get("detail", {}).get("message", response.text)
        except Exception:
            err_detail = response.text
        raise Exception(f"ElevenLabs TTS failed: {err_detail}")

async def generate_tts_audio(text: str, output_path: str, voice_id: str = "ar-EG-ShakirNeural"):
    """
    Generates high-quality Arabic TTS audio. Automatically detects if voice_id is ElevenLabs
    (20-char alphanumeric without hyphens) or Edge-TTS (with hyphens).
    """
    if "-" not in voice_id:
        # Run synchronous ElevenLabs API call in an executor thread to avoid blocking the asyncio event loop
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, generate_elevenlabs_tts, text, output_path, voice_id)
    else:
        communicate = edge_tts.Communicate(text, voice_id)
        await communicate.save(output_path)

def transcribe_audio_with_whisper(audio_path: str):
    """
    Transcribes audio using OpenAI Whisper to get word-level timestamps.
    """
    print("Loading Whisper model (tiny)...")
    # 'tiny' is very small (~75MB) and runs extremely fast on CPU
    model = whisper.load_model("tiny")
    
    print("Transcribing audio...")
    result = model.transcribe(audio_path, word_timestamps=True, language="ar")
    
    words_data = []
    for segment in result.get("segments", []):
        for word_info in segment.get("words", []):
            words_data.append({
                "word": word_info["word"].strip(),
                "start": word_info["start"],
                "end": word_info["end"]
            })
            
    return words_data

def build_video_with_captions(audio_path: str, words_data: list, output_video_path: str, background_image_path: str = None):
    """
    Uses MoviePy to construct the final premium 9:16 vertical video.
    Merges background visuals with generated TTS audio and overlays dynamic captions.
    Optimized for extremely fast CPU rendering (540x960 resolution, 20fps).
    """
    print("Building video using MoviePy (Optimized 540x960 @20fps)...")
    
    # Load audio to get its duration
    audio = AudioFileClip(audio_path)
    duration = audio.duration
    
    # Define vertical canvas (540x960 - 9:16 Aspect Ratio)
    # If no background image is provided, we create a beautiful dark gradient motion background programmatically.
    if background_image_path and os.path.exists(background_image_path):
        bg_clip = ImageClip(background_image_path).with_duration(duration)
    else:
        # Create a premium sleek dark gradient image
        # For simplicity, we create a solid dark aesthetic background clip (color: deep dark blue/gray #0f172a)
        # Using moviepy ColorClip
        bg_clip = ColorClip(size=(540, 960), color=[15, 23, 42], duration=duration)
    
    from PIL import Image, ImageDraw, ImageFont
    
    def create_caption_frame(text, width=540, height=960):
        # Create a transparent PIL image
        img = Image.new('RGBA', (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        
        # Load a default font or standard Arial
        try:
            # Try to use a common Windows font
            font = ImageFont.truetype("arial.ttf", 32)
        except IOError:
            font = ImageFont.load_default()
            
        # Draw a beautiful dark glassmorphic card behind the text in the lower third (perfect for TikTok/Reels captions)
        card_w, card_h = 460, 120
        card_x = (width - card_w) // 2
        card_y = height - card_h - 150 # Shifted to lower third for modern feel
        
        # Draw card background
        draw.rounded_rectangle(
            [card_x, card_y, card_x + card_w, card_y + card_h],
            radius=15,
            fill=(30, 41, 59, 220), # Semi-transparent slate-800
            outline=(99, 102, 241, 255), # Bright indigo border
            width=2
        )
        
        # Calculate text position using draw.textbbox
        bbox = draw.textbbox((0, 0), text, font=font)
        text_w = bbox[2] - bbox[0]
        text_h = bbox[3] - bbox[1]
        
        tx = (width - text_w) // 2
        ty = card_y + (card_h - text_h) // 2 - 5
        
        # Draw text with shadow
        draw.text((tx+2, ty+2), text, font=font, fill=(0, 0, 0, 100)) # Shadow
        draw.text((tx, ty), text, font=font, fill=(255, 255, 255, 255)) # Main Text
        
        import numpy as np
        return np.array(img)

    # Let's group words into short phrases (e.g., 2-3 words per subtitle frame)
    phrase_clips = []
    words_per_phrase = 3
    
    for i in range(0, len(words_data), words_per_phrase):
        chunk = words_data[i:i+words_per_phrase]
        phrase_text = " ".join([w["word"] for w in chunk])
        start_time = chunk[0]["start"]
        end_time = chunk[-1]["end"]
        
        # Generate PIL caption image
        caption_np = create_caption_frame(phrase_text)
        
        # Create MoviePy ImageClip from numpy array (RGBA)
        caption_clip = ImageClip(caption_np).with_start(start_time).with_duration(end_time - start_time)
        
        phrase_clips.append(caption_clip)
        
    # Combine background and captions
    video = CompositeVideoClip([bg_clip] + phrase_clips).with_audio(audio)
    
    # Write output file
    print("Writing optimized output video file...")
    video.write_videofile(
        output_video_path,
        fps=20, # Reduced to 20fps for faster compile speeds
        codec="libx264",
        audio_codec="aac",
        logger="bar"
    )
    
    # Close clips
    audio.close()
    bg_clip.close()
    for c in phrase_clips:
        c.close()
        
    print("Video generation completed successfully!")
    return output_video_path

# Quick wrapper for the async TTS generation inside a synchronous environment
def run_tts_sync(text: str, output_path: str):
    asyncio.run(generate_tts_audio(text, output_path))
