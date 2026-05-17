import requests
import json

def test_generation(voice_id, suffix):
    url = "http://localhost:8000/api/video/generate"
    data = {
        "script_id": 2,
        "voice_id": voice_id
    }
    
    print(f"\n==========================================")
    print(f"Triggering generation for voice: {voice_id}")
    print(f"==========================================")
    
    try:
        response = requests.post(url, data=data)
        if response.status_code == 200:
            res_data = response.json()
            print("Status: SUCCESS!")
            print("Extracted Voiceover Text:")
            print(res_data["data"]["voiceover_extracted"])
            print(f"Video URL: {res_data['data']['video_url']}")
            print(f"Total Words Captioned: {res_data['data']['total_words_captioned']}")
        else:
            print(f"Status: FAILED (Code {response.status_code})")
            print("Response:", response.text)
    except Exception as e:
        print("Error:", e)

if __name__ == "__main__":
    # Test Shakir
    test_generation("ar-EG-ShakirNeural", "shakir")
    # Test Salma
    test_generation("ar-EG-SalmaNeural", "salma")
