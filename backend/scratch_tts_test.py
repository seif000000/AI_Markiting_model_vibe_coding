import asyncio
import edge_tts

async def main():
    text = "يا فندم، أهلاً بك في موقع صفحات ضوء القمر. إحنا بنقترح عليك روايات ممتازة تناسب شخصيتك بالظبط!"
    
    # 1. Generate Shakir (Male)
    print("Generating Shakir...")
    communicate = edge_tts.Communicate(text, "ar-EG-ShakirNeural")
    await communicate.save("test_shakir.mp3")
    
    # 2. Generate Salma (Female)
    print("Generating Salma...")
    communicate = edge_tts.Communicate(text, "ar-EG-SalmaNeural")
    await communicate.save("test_salma.mp3")
    
    print("Done generating test audios!")

if __name__ == "__main__":
    asyncio.run(main())
