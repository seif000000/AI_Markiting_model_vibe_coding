import google.generativeai as genai
import os
from dotenv import load_dotenv

load_dotenv()
api_key = os.getenv("GEMINI_API_KEY")
if api_key:
    genai.configure(api_key=api_key)

def generate_video_script(topic: str = None, platform: str = "tiktok", article_context: str = None):
    """
    Generate a highly tailored video script based either on a generic topic
    or using the rich, scraped context of an actual website/article from the DB.
    """
    if not api_key:
        return {"error": "GEMINI_API_KEY is missing."}
        
    # Constructing a dynamic prompt based on whether we have rich website context
    if article_context:
        prompt = f"""
        أنت صانع محتوى محترف (Content Creator) ومسوق ذكي على السوشيال ميديا.
        المطلوب منك كتابة سكريبت فيديو لمنصة {platform} بناءً على البيانات والتحليلات الحقيقية والمفصلة للموقع التالي:
        
        [تفاصيل الموقع والمحتوى المستخرج]:
        {article_context}
        
        شروط السكريبت (هام جداً):
        1. لا تستخدم كلاماً عاماً أو حشواً! استخدم الميزات الحقيقية والمفصلة المذكورة أعلاه (مثال: لو الموقع عن ترشيحات الكتب بناءً على الشخصية، اتكلم عن الميزة دي بالتفصيل واشرح للناس بتشتغل إزاي).
        2. Hook (خطاف): أول 3 ثواني لازم تكون جملة تشد الانتباه جداً وتخاطب المشكلة الحقيقية للجمهور المستهدف للموقع.
        3. Body (المحتوى): شرح سريع، شيق ومقنع لمميزات الموقع الفعلية وكيف يحل مشكلة المشاهد.
        4. CTA (دعوة لاتخاذ إجراء): طلب واضح وذكي في النهاية يربط المشاهد بالموقع.
        5. اكتب بلهجة عامية مصرية "بيزنس كاجوال" قريبة من الشباب وتجذب التفاعل.
        
        الرجاء تنسيق الرد كالتالي:
        الـ Hook: ...
        السكريبت (الصوت واللقطات): ...
        نصائح للمونتاج والتأثيرات (SFX & Visuals): ...
        """
    else:
        prompt = f"""
        أنت صانع محتوى محترف (Content Creator) على منصات السوشيال ميديا.
        المطلوب منك كتابة سكريبت فيديو لمنصة {platform} عن الموضوع التالي: "{topic}"
        
        شروط السكريبت:
        1. Hook (خطاف): أول 3 ثواني لازم تكون جملة تشد الانتباه جداً وتخلي المشاهد ميعملش سكرول.
        2. Body (المحتوى): قصير، مباشر، وسريع الإيقاع (يناسب فيديوهات الريلز/تيك توك لمدة 30-60 ثانية).
        3. CTA (دعوة لاتخاذ إجراء): طلب واضح من المشاهد في النهاية (فولو، لايك، أو يزور الرابط).
        4. اكتب بلهجة عامية مصرية مبسطة.
        
        الرجاء تنسيق الرد كالتالي:
        الـ Hook: ...
        السكريبت (الصوت): ...
        نصائح للمونتاج (إيفيكتات مقترحة): ...
        """
    
    try:
        model = genai.GenerativeModel('gemini-flash-latest')
        response = model.generate_content(prompt)
        
        return {
            "success": True,
            "platform": platform,
            "script_content": response.text
        }
    except Exception as e:
         return {"error": f"Error generating script: {str(e)}"}
