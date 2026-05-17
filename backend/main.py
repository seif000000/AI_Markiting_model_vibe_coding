from fastapi import FastAPI, HTTPException, Depends, File, UploadFile, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.orm import Session
import os
import shutil

from database import engine, Base, get_db, SEOArticle, SocialScript
from agents.seo_agent import generate_seo_content
from agents.social_media_agent import generate_video_script
from video_editor import (
    clean_script_for_voiceover,
    generate_tts_audio,
    transcribe_audio_with_whisper,
    build_video_with_captions
)

app = FastAPI(title="AI Marketing Tool API")

# Ensure static directories exist for generated assets
os.makedirs("static/audio", exist_ok=True)
os.makedirs("static/videos", exist_ok=True)

# Mount static files to serve generated video and audio directly
app.mount("/static", StaticFiles(directory="static"), name="static")

# Initialize SQLite DB via SQLAlchemy
Base.metadata.create_all(bind=engine)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class SEORequest(BaseModel):
    target_url: str

class SocialRequest(BaseModel):
    topic: str = None
    article_id: int = None
    platform: str = "tiktok"

class VideoRequest(BaseModel):
    script_id: int

@app.get("/")
def read_root():
    return {"status": "ok", "message": "AI Marketing Tool Backend is running (ORM Version)!"}

@app.post("/api/seo/generate")
def generate_seo(request: SEORequest, db: Session = Depends(get_db)):
    result = generate_seo_content(request.target_url)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
        
    db_article = SEOArticle(
        target_url=result["target_url"],
        meta_tags=result["meta_tags"],
        keywords=result["keywords"],
        article_content=result["article_content"]
    )
    db.add(db_article)
    db.commit()
    db.refresh(db_article)
    
    result["id"] = db_article.id
    
    return {"status": "success", "message": "SEO Content generated and saved successfully", "data": result}

@app.get("/api/seo/articles")
def get_articles(db: Session = Depends(get_db)):
    articles = db.query(SEOArticle).order_by(SEOArticle.created_at.desc()).all()
    return {"status": "success", "data": articles}

@app.post("/api/social/generate_script")
def generate_social(request: SocialRequest, db: Session = Depends(get_db)):
    article_context = None
    topic_name = request.topic
    
    if request.article_id:
        article = db.query(SEOArticle).filter(SEOArticle.id == request.article_id).first()
        if not article:
            raise HTTPException(status_code=404, detail="SEO Article not found in database.")
        article_context = f"Target URL: {article.target_url}\nKeywords: {article.keywords}\nMeta Tags: {article.meta_tags}\nContent: {article.article_content}"
        topic_name = f"Script based on Website: {article.target_url}"
    elif not request.topic:
        raise HTTPException(status_code=400, detail="Either 'topic' or 'article_id' must be provided.")
        
    result = generate_video_script(
        topic=topic_name, 
        platform=request.platform, 
        article_context=article_context
    )
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
        
    db_script = SocialScript(
        topic=topic_name,
        platform=result["platform"],
        script_content=result["script_content"]
    )
    db.add(db_script)
    db.commit()
    db.refresh(db_script)
    
    result["id"] = db_script.id
    result["topic"] = topic_name
    
    return {"status": "success", "message": "Social Script generated and saved successfully", "data": result}

@app.get("/api/social/scripts")
def get_scripts(db: Session = Depends(get_db)):
    scripts = db.query(SocialScript).order_by(SocialScript.created_at.desc()).all()
    return {"status": "success", "data": scripts}

@app.get("/api/video/voices")
def get_available_voices():
    """
    Returns a clean, structured list of all premium Arabic and international voices
    supported by both Edge-TTS (free fallback) and ElevenLabs (premium human-grade),
    enabling rich frontend selection.
    """
    voices = [
        # ElevenLabs Premium Human Voices
        {"id": "pNInz6obpgDQGcFmaJgB", "name": "آدم (Adam - Premium)", "lang": "بشري فائق الواقعية (العربية/المصرية)", "gender": "ذكر", "dialect": "Premium Human Voice"},
        {"id": "hpp4J3VqNfWAUOO0d1Us", "name": "بيلا (Bella - Premium)", "lang": "بشري فائق الواقعية (العربية/المصرية)", "gender": "أنثى", "dialect": "Premium Human Voice"},
        {"id": "TX3LPaxmHKxFdv7VOQHJ", "name": "ليام (Liam - TikTok/Shorts Creator)", "lang": "بشري فائق الواقعية (العربية/المصرية)", "gender": "ذكر", "dialect": "Premium Human Voice"},
        {"id": "cgSgspJ2msm6clMCkdW9", "name": "جيسيكا (Jessica - Playful)", "lang": "بشري فائق الواقعية (العربية/المصرية)", "gender": "أنثى", "dialect": "Premium Human Voice"},
        
        # Edge-TTS Free Dialects
        {"id": "ar-EG-ShakirNeural", "name": "شاكر (Shakir - Free)", "lang": "العربية (مصر)", "gender": "ذكر", "dialect": "Egyptian Arabic (Free)"},
        {"id": "ar-EG-SalmaNeural", "name": "سلمى (Salma - Free)", "lang": "العربية (مصر)", "gender": "أنثى", "dialect": "Egyptian Arabic (Free)"},
        {"id": "ar-SA-HamedNeural", "name": "حامد (Hamed)", "lang": "العربية (السعودية)", "gender": "ذكر", "dialect": "Saudi Arabic"},
        {"id": "ar-SA-ZariyahNeural", "name": "زارية (Zariyah)", "lang": "العربية (السعودية)", "gender": "أنثى", "dialect": "Saudi Arabic"},
        {"id": "ar-AE-HamdanNeural", "name": "حمدان (Hamdan)", "lang": "العربية (الإمارات)", "gender": "ذكر", "dialect": "UAE Arabic"},
        {"id": "ar-AE-FatimaNeural", "name": "فاطمة (Fatima)", "lang": "العربية (الإمارات)", "gender": "أنثى", "dialect": "UAE Arabic"},
        {"id": "ar-JO-TaimNeural", "name": "تيم (Taim)", "lang": "العربية (الأردن)", "gender": "ذكر", "dialect": "Jordanian Arabic"},
        {"id": "ar-JO-SanaNeural", "name": "سناء (Sana)", "lang": "العربية (الأردن)", "gender": "أنثى", "dialect": "Jordanian Arabic"},
        {"id": "ar-KW-FahedNeural", "name": "فهد (Fahed)", "lang": "العربية (الكويت)", "gender": "ذكر", "dialect": "Kuwaiti Arabic"},
        {"id": "ar-KW-NouraNeural", "name": "نورة (Noura)", "lang": "العربية (الكويت)", "gender": "أنثى", "dialect": "Kuwaiti Arabic"},
        {"id": "en-US-GuyNeural", "name": "Guy (Male)", "lang": "English (US)", "gender": "Male", "dialect": "US English"},
        {"id": "en-US-JennyNeural", "name": "Jenny (Female)", "lang": "English (US)", "gender": "Female", "dialect": "US English"}
    ]
    return {"status": "success", "data": voices}

@app.post("/api/video/generate")
async def generate_video(
    script_id: int = Form(...),
    voice_id: str = Form("ar-EG-ShakirNeural"),
    audio_file: UploadFile = File(None),
    db: Session = Depends(get_db)
):
    # 1. Fetch script from DB
    script = db.query(SocialScript).filter(SocialScript.id == script_id).first()
    if not script:
        raise HTTPException(status_code=404, detail="Social script not found in database.")
        
    video_filename = f"video_{script_id}.mp4"
    video_path = os.path.join("static", "videos", video_filename)
    
    # 2. Setup Audio Path (Custom uploaded or generated TTS)
    if audio_file:
        print("Using custom uploaded voiceover...")
        audio_ext = os.path.splitext(audio_file.filename)[1] or ".mp3"
        audio_filename = f"custom_voiceover_{script_id}{audio_ext}"
        audio_path = os.path.join("static", "audio", audio_filename)
        
        try:
            with open(audio_path, "wb") as buffer:
                shutil.copyfileobj(audio_file.file, buffer)
            voiceover_text = "Custom User Voiceover Uploaded"
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to save custom audio file: {str(e)}")
    else:
        # Generate clean voiceover using Gemini
        print("Extracting clean voiceover...")
        voiceover_text = clean_script_for_voiceover(script.script_content)
        if "Error" in voiceover_text:
            raise HTTPException(status_code=400, detail=voiceover_text)
            
        audio_filename = f"voiceover_{script_id}.mp3"
        audio_path = os.path.join("static", "audio", audio_filename)
        
        # Generate TTS audio file (Egyptian Arabic or selected voice)
        print(f"Generating TTS voiceover with voice: {voice_id}...")
        try:
            await generate_tts_audio(voiceover_text, audio_path, voice_id)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"TTS generation failed: {str(e)}")
        
    # 3. Transcribe audio with Whisper to get word-level timestamps
    print("Transcribing with Whisper...")
    try:
        words_data = transcribe_audio_with_whisper(audio_path)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Whisper transcription failed: {str(e)}")
        
    # 4. Build the premium vertical video with dynamic captions
    print("Building final video file...")
    try:
        build_video_with_captions(
            audio_path=audio_path,
            words_data=words_data,
            output_video_path=video_path
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Video composition failed: {str(e)}")
        
    # 5. Return the served static URL of the completed video
    video_url = f"http://localhost:8000/static/videos/{video_filename}"
    
    return {
        "status": "success",
        "message": "Video generated successfully!",
        "data": {
            "video_url": video_url,
            "voiceover_extracted": voiceover_text,
            "total_words_captioned": len(words_data)
        }
    }
