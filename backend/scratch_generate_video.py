import requests

def main():
    url = "http://localhost:8000/api/video/generate"
    data = {
        "script_id": 2,
        "voice_id": "pNInz6obpgDQGcFmaJgB"
    }
    print("Sending request to compile video with ElevenLabs Premium Human voice...")
    response = requests.post(url, data=data)
    if response.status_code == 200:
        print("Video generation SUCCESS!")
        print(response.json())
    else:
        print(f"FAILED (Status {response.status_code}):")
        print(response.text)

if __name__ == "__main__":
    main()
