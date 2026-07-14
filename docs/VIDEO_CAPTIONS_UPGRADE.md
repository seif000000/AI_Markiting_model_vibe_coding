# ترقية دقة الكابشن + خطة أدوات الفيديو (faster-whisper large-v3)

> ملف مرجعي بكل الخطوات اللي اتعملت عشان نفتكرها بعدين، وليه اتعملت كده.
> آخر تحديث: 2026-07-13
>
> ⚠️ **تصحيح مهم (2026-07-13):** الكلام اللي تحت عن "الجهاز CPU only" **طلع غلط**. الجهاز
> فيه كارت **NVIDIA RTX 3070**! السبب إن `torch` المتسطّب نسخة CPU-only. التفاصيل
> والتسريع الكامل بالـ GPU في [القسم 8](#8-تحديث-2026-07-13-تسريع-الرندر-بالـ-gpu).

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

- **Qwen3-VL-8B:** يتفرّج على مشاهد الفيديو المرفوع ويقترح أحسن لقطات / مكان الإيفكتات (زي فكرة Opus.pro بس مجاني ومحلي). **دلوقتي بقى ممكن** لأن فيه GPU (RTX 3070).
- **قص تلقائي (auto-clip):** whisper + LLM يحدد أقوى جمل في محاضرة طويلة ويقصّها Shorts بكابشن — نعملها بأدواتنا من غير Opus.

---

## 8) تحديث 2026-07-13: تسريع الرندر بالـ GPU

### المشكلة اللي بدأنا منها
المستخدم رفع فيديو عشان يتعملّه كابشن، والـ progress bar **وقف عند 60%**. التشخيص:
- الفيديو **مكانش معلّق** — كان بيرندر بس **بطيء جدًا**: فيديو دقيقة واحدة بـ **60fps** أخد **~7 دقايق** على الـ CPU.
- الـ **بار اتجمّد عند 60%** لأن شغل MoviePy التقيل (بيبني كل فريم في بايثون) بيخنق الـ event loop فمابيعرفش يحدّث النسبة. لما خلّص نطّ 100%.

### الاكتشاف الكبير: فيه GPU!
`torch.cuda.is_available()` بترجّع False **مش** لأن مفيش كارت، لكن لأن نسخة torch المتسطّبة CPU-only.
الحقيقة: الجهاز فيه **NVIDIA RTX 3070 (8GB)**، والـ `ffmpeg` بتاعنا بيدعم **`h264_nvenc`** (encode على الـ GPU).

### اللي اتعمل (بالترتيب)

**1) تفعيل الـ GPU encode + fallback** — `composer.py` → `_pick_encoder()`
- بيختار `h264_nvenc` (GPU) تلقائي لو ffmpeg بيدعمه، وإلا `libx264` (CPU) — عشان الـ portability.
- تحكّم: `VIDEO_ENCODER=auto|cpu`.

**2) تقليل الـ fps** — `composer.py` → `_CAPTION_MAX_FPS` (افتراضي 30)
- الفيديوهات غالبًا 60fps بس MoviePy بيبني كل فريم على CPU — تنزيلها لـ 30 بيوفّر ~نص الشغل.
- تحكّم: `CAPTION_MAX_FPS`.

**3) 🚀 أكبر تسريع: حرق الكابشن بـ ffmpeg بدل MoviePy** — `subtitles.py` (جديد) + `composer.py` → `_caption_via_ffmpeg()`
- بدل ما MoviePy يركّب كل فريم في بايثون، بنعمل ملف **`.ass`** ونديه لفلتر `subtitles` بتاع ffmpeg → بيرندر في C ويعمل encode على الـ GPU.
- **النتيجة: من 7 دقايق (CPU) / 3.7 دقيقة (GPU encode بس) → ~5 ثواني.** (اتقاست فعليًا: 5.1–5.4s لفيديو دقيقة.)
- بيدعم كمان **effect الـ zoom (Ken Burns)** عن طريق فلتر `zoompan` بتاع ffmpeg — فالـ effect ده بقى سريع برضه (اتقاس: 7.2s بالزوم). أي effect تاني مش مدعوم في ffmpeg بيرجع لـ MoviePy تلقائي.
- تحكّم: `CAPTION_ENGINE=ffmpeg|moviepy`.

**4) فونت العربي في libass** — `composer.py` → `_stage_caption_font()`
- الـ ffmpeg الجاهز مفيهوش fontconfig، فكان بيطلّع **مربّعات (□)** مكان الهمزة والتشكيل.
- الحل: بننسخ فونت **Segoe UI** (بيموضّع التشكيل صح، عكس Arial) جوه فولدر الخرج ونستخدم `fontsdir=.` (عشان الـ colon في مسارات ويندوز بيبوّظ الفلتر).
- تحكّم/نقل: `CAPTION_FONT_FILE` + `CAPTION_FONT_NAME` (لو حبيت تجمّع فونت داخل الريبو).

**5) تنظيف الـ jobs المعلّقة عند الإقلاع** — `database.py` → `reset_orphaned_video_jobs()` + `main.py`
- أي job فضل "running" بعد restart/كراش بيتعلّم **"failed"** بدل ما يفضل واقف عند نسبته للأبد.

**6) whisper على الـ GPU** — `whisper_asr.py`
- ctranslate2 بيشوف الـ GPU وبيدعم `float16`. محتاج بس مكتبات CUDA وقت التشغيل:
  ```bash
  ./.venv310/Scripts/python.exe -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12
  ```
  (بتتسطّب جوه `.venv310` = جوه المشروع، ~1.5 جيجا.)
- الكود بيسجّل مجلدات الـ DLLs دي على مسار البحث (`_register_cuda_dll_dirs()`) لأن ويندوز مش بيلاقيها لوحده.
- **fallback أمان:** لو الـ GPU/مكتبات CUDA مش موجودة، بيرجع تلقائي لـ CPU int8 — فمفيش رندر بيموت.
- الإعداد بقى `WHISPER_DEVICE=cuda` + `WHISPER_COMPUTE=float16`.

### إعدادات `.env` الجديدة (كلها في `.env.example`)
```env
WHISPER_DEVICE=cuda          # GPU (fallback تلقائي للـ cpu)
WHISPER_COMPUTE=float16      # int8 على الـ cpu
VIDEO_ENCODER=auto           # nvenc GPU أو cpu
CAPTION_ENGINE=ffmpeg        # السريع (أو moviepy)
CAPTION_MAX_FPS=30
```

### ملاحظة portability (مهمة)
- **كل اللي بيشتغل وقت التشغيل جوه المشروع:** المكتبات في `backend\.venv310\`، الموديل في `backend\models\`، الفونت بيتنسخ في `storage\`.
- **الاستثناء:** كاش تحميل pip بيبقى برّه (`AppData\Local\pip\cache`) — بس ده كاش مؤقّت مش لازم وقت التشغيل.
- لو نقلت لجهاز تاني: الموديل والكود بيتنقلوا بالنسخ، بس الأفضل تعيد إنشاء `.venv310` + `pip install` على الجهاز الجديد (البيئات الافتراضية مش دايمًا بتشتغل بالنسخ المباشر).
