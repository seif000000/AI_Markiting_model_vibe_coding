import asyncio
import edge_tts
import os

async def generate_samples():
    text = "أهلاً بيك يا فندم في صفحات ضوء القمر! إحنا هنا بنساعدك تلاقي أحسن الروايات والكتب اللي تناسب شخصيتك بالظبط، من غير أي حيرة."
    
    os.makedirs(os.path.join("static", "audio"), exist_ok=True)
    
    voices = {
        "shakir_egyptian_male": "ar-EG-ShakirNeural",
        "salma_egyptian_female": "ar-EG-SalmaNeural",
        "hamed_saudi_male": "ar-SA-HamedNeural",
        "zariyah_saudi_female": "ar-SA-ZariyahNeural"
    }
    
    print("Starting voice sample generation...")
    for name, voice_id in voices.items():
        output_path = os.path.join("static", "audio", f"{name}.mp3")
        print(f"Generating voice '{name}' using {voice_id}...")
        communicate = edge_tts.Communicate(text, voice_id)
        await communicate.save(output_path)
        print(f"Saved: {output_path}")
        
    print("All voice samples generated successfully!")

if __name__ == "__main__":
    asyncio.run(generate_samples())
