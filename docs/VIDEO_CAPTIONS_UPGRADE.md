# ترقية دقة الكابشن + خطة أدوات الفيديو (faster-whisper large-v3)

> ملف مرجعي بكل الخطوات اللي اتعملت عشان نفتكرها بعدين، وليه اتعملت كده.
> آخر تحديث: 2026-07-12

---

## 1) الخلاصة (ليه عملنا ده؟)

الكابشن كان بيطلع غلط في العربي لأن الموشغّل كان **Whisper `tiny`** (أضعف موديل).
الجهاز **CPU only (مفيش GPU)**، فاخترنا الحل اللي يجمع بين **أعلى دقة** و**التشغيل على CPU**:

**`faster-whisper` بموديل `large-v3` بصيغة `int8`.**

- `faster-whisper` = نفس Whisper بتاع OpenAI بس متبني على CTranslate2 → أسرع وأخف بكتير على الـ CPU.
- `large-v3` = أدق موديل في العربي/المصري.
- `int8` = يخلّي large-v3 يشتغل على CPU عادي من غير كارت شاشة.

---

## 2) تقييم الـ 5 أدوات اللي اتسألنا عنها

| الأداة | تنفع للبروجكت؟ | تتنزّل وتشتغل عندنا؟ | القرار |
|--------|----------------|----------------------|--------|
| **Whisper large-v3** | ✅ قلب دقة الكابشن | ✅ مجاني ومفتوح، شغّال على CPU | **اتعمل ✅** |
| **Opus.pro** | فكرة القص التلقائي حلوة | ❌ SaaS مقفول بفلوس | فكرة نعملها إحنا لاحقاً بـ whisper+LLM |
| **Runway Gen-4** | ❌ توليد فيديو من الصفر مش مونتاج | ❌ كلاود مدفوع | مؤجّل / مش الاستخدام بتاعنا |
| **Kling** | ❌ توليد فيديو | ❌ كلاود مدفوع | مؤجّل |
| **Qwen3-VL-8B** | ✅ يفهم مشاهد الفيديو / يلاقي أحسن لقطات | ⚠️ محتاج GPU (8B على CPU بطيء) | Phase-2 لما يبقى فيه كارت |

**النتيجة:** الوحيد المفيد + الشغّال على الجهاز دلوقتي هو **Whisper large-v3**، وهو اللي اتنفّذ.

---

## 3) الخطوات اللي اتعملت بالظبط

### أ) تسطيب المكتبة (جوه الـ venv بتاع البروجكت)
```bash
cd backend
./.venv310/Scripts/python.exe -m pip install faster-whisper
# النتيجة: faster-whisper 1.2.1 ✅
```

### ب) الكود: `backend/app/providers/speech/whisper_asr.py`
- اتعاد كتابته يستخدم **faster-whisper** الأول، ولو مش متسطبة يرجع لـ **openai-whisper** (fallback).
- الموديل بيتحمّل مرة واحدة و**يتكاش** (مايتحمّلش كل مرة).
- **أهم نقطة للنقل بين الأجهزة:** أوزان الموديل بتتحمّل **جوه البروجكت** في:
  ```
  backend/models/whisper/
  ```
  عن طريق `download_root` — فلو نقلت الفولدر لجهاز تاني، الموديل بيتنقل معاه، مش هيتنزّل تاني.
- المسار النسبي بيتحوّل لمطلق نسبةً لفولدر `backend/` عشان يشتغل من أي مكان تشغيل.

### ج) الإعدادات: `backend/.env`
```env
WHISPER_MODEL=large-v3
WHISPER_DEVICE=cpu           # خليها cuda لو فيه كارت NVIDIA
WHISPER_COMPUTE=int8         # float16 لو cuda
WHISPER_DOWNLOAD_ROOT=models/whisper   # الأوزان جوه البروجكت (قابل للنقل)
```
(نفس الشرح موجود في `backend/.env.example`.)

### د) قائمة الاعتماديات: `backend/requirements-media.txt`
اتضاف `faster-whisper` كـ ASR أساسي، و`openai-whisper` اتساب كـ fallback.

### هـ) `.gitignore`
اتضاف `backend/models/` عشان أوزان الموديل (~1.5 جيجا) ماتترفعش على git.

---

## 4) إزاي تشغّل من الأول (على أي جهاز)

```bash
# 1) الاعتماديات (مرة واحدة)
cd backend
python -m venv .venv310                       # لازم Python 3.10+
./.venv310/Scripts/python.exe -m pip install -r requirements.txt
./.venv310/Scripts/python.exe -m pip install -r requirements-media.txt

# 2) الباك
./.venv310/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

# 3) الفرونت (في تيرمينال تانية)
cd frontend
npm install
npm run dev
```
- الموقع: http://localhost:3000 — الـ API: http://127.0.0.1:8000/docs
- **أول تفريغ صوت** هينزّل large-v3 مرة واحدة جوه `backend/models/whisper/` (~1.5 جيجا) — بعد كده بيشتغل أوفلاين.

---

## 5) لو الـ CPU ضعيف والتفريغ بطيء

غيّر الموديل في `backend/.env` لواحد أسرع (دقة أقل شوية):
```env
WHISPER_MODEL=medium     # أو small / base
```

---

## 6) ملاحظة عن أخطاء الـ IDE (مش أخطاء حقيقية)

لو ظهر في المحرر: `Cannot find module 'faster_whisper'` أو `moviepy` —
ده لأن الـ IDE بيستخدم `C:\Python314` بدل الـ `.venv310`.
الحل: من VS Code شغّل **"Python: Select Interpreter"** واختار:
```
backend/.venv310/Scripts/python.exe
```
(الكود بيشتغل صح وقت التشغيل — الخطأ في المحرر بس.)

---

## 7) أفكار Phase-2 (لما يبقى فيه GPU)

- **Qwen3-VL-8B:** يتفرّج على مشاهد الفيديو المرفوع ويقترح أحسن لقطات / مكان الإيفكتات (زي فكرة Opus.pro بس مجاني ومحلي).
- **قص تلقائي (auto-clip):** whisper + LLM يحدد أقوى جمل في محاضرة طويلة ويقصّها Shorts بكابشن — نعملها بأدواتنا من غير Opus.
