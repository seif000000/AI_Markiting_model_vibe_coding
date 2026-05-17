from sqlalchemy import create_engine, Column, Integer, String, Text, DateTime
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from datetime import datetime

SQLALCHEMY_DATABASE_URL = "sqlite:///./marketing_tool.db"

engine = create_engine(
    SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False}
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

class SEOArticle(Base):
    __tablename__ = "seo_articles"

    id = Column(Integer, primary_key=True, index=True)
    target_url = Column(String, index=True)
    meta_tags = Column(Text)
    keywords = Column(Text)
    article_content = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)

class SocialScript(Base):
    __tablename__ = "social_scripts"

    id = Column(Integer, primary_key=True, index=True)
    topic = Column(String, index=True)
    platform = Column(String)
    script_content = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)

# Create tables
Base.metadata.create_all(bind=engine)

# Dependency for FastAPI
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
