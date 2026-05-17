import requests
from bs4 import BeautifulSoup
import google.generativeai as genai
import os
import json
from dotenv import load_dotenv

load_dotenv()

api_key = os.getenv("GEMINI_API_KEY")
if api_key:
    genai.configure(api_key=api_key)

def scrape_website(url: str):
    """Simple scraper using BeautifulSoup to extract text from a URL"""
    try:
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'}
        response = requests.get(url, headers=headers, timeout=15)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, 'html.parser')
        
        title = soup.title.string if soup.title else ""
        paragraphs = soup.find_all('p')
        text_content = " ".join([p.get_text() for p in paragraphs])
        
        return f"Title: {title}\n\nContent: {text_content[:3000]}"
    except Exception as e:
        return f"Error scraping website: {str(e)}"

def generate_seo_content(url: str):
    """Agent function to scrape site and generate SEO content using Gemini in JSON format"""
    if not api_key:
        return {"error": "GEMINI_API_KEY is missing in .env file."}

    scraped_data = scrape_website(url)
    
    if "Error scraping website" in scraped_data:
        return {"error": scraped_data}
    
    prompt = f"""
    أنت خبير سيو (SEO) محترف وكاتب محتوى تسويقي.
    قمت بجمع هذه البيانات من موقع المنافس:
    {scraped_data}
    
    الملقب منك استخراج الكلمات المفتاحية، الميتا تاجز، وكتابة 3 مقالات تسويقية حصرية باللغة العربية متوافقة مع السيو لمنافسة هذا الموقع.
    
    يجب أن تكون الإجابة عبارة عن كود JSON صالح (Valid JSON) فقط، ولا تكتب أي كلام خارجي أو علامات markdown خارج كود الـ JSON.
    استخدم الهيكل التالي للـ JSON:
    {{
        "keywords": "اكتب الكلمات المفتاحية هنا مفصولة بفواصل",
        "meta_title": "عنوان السيو المقترح للموقع الجديد",
        "meta_description": "وصف السيو المقترح للموقع الجديد",
        "articles": "اكتب الـ 3 مقالات هنا بشكل منسق واحترافي بأسلوب Markdown مع العناوين والفقرات"
    }}
    """
    
    try:
        model = genai.GenerativeModel('gemini-flash-latest')
        # Instruct Gemini to return a JSON object
        response = model.generate_content(
            prompt, 
            generation_config={"response_mime_type": "application/json"}
        )
        
        # Parse the JSON response
        data = json.loads(response.text)
        
        meta_tags_str = f"Title: {data.get('meta_title', '')}\nDescription: {data.get('meta_description', '')}"
        
        return {
            "success": True,
            "target_url": url,
            "keywords": data.get("keywords", ""),
            "meta_tags": meta_tags_str,
            "article_content": data.get("articles", "")
        }
    except json.JSONDecodeError:
        # Fallback in case JSON parsing fails
        return {
            "success": True,
            "target_url": url,
            "keywords": "خطأ في قراءة الكلمات المفتاحية كـ JSON",
            "meta_tags": "خطأ في قراءة الميتا تاجز كـ JSON",
            "article_content": response.text if 'response' in locals() else "فشل توليد المحتوى"
        }
    except Exception as e:
         return {"error": f"Error generating content: {str(e)}"}
