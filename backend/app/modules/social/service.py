"""Social agent service — platform-native post generation via the gateway."""
from __future__ import annotations

from typing import List

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BadRequestError, ProviderError
from app.core.json_utils import extract_json
from app.infrastructure.models.social import SocialPost
from app.infrastructure.repositories.social_repo import SocialPostRepository
from app.modules.projects.service import ProjectService
from app.modules.social import prompts
from app.providers.llm.gateway import LLMGateway


class SocialService:
    def __init__(self, session: AsyncSession, gateway: LLMGateway):
        self.session = session
        self.gateway = gateway
        self.projects = ProjectService(session)
        self.posts = SocialPostRepository(session)

    async def generate(
        self, workspace_id: str, project_id: str, platform: str, topic: str,
        tone: str, count: int, language: str, provider,
    ) -> List[SocialPost]:
        if platform not in prompts.SUPPORTED_PLATFORMS:
            raise BadRequestError(
                f"Unsupported platform '{platform}'. Use one of: {', '.join(prompts.SUPPORTED_PLATFORMS)}."
            )
        project = await self.projects.get_scoped(workspace_id, project_id)
        prompt = prompts.social_posts(project, platform, topic, tone, count, language)
        result = await self.gateway.prompt(
            prompt, system=prompts.SOCIAL_SYSTEM, provider=provider, json_mode=True, temperature=0.85
        )
        data = extract_json(result.text, default=None)
        posts_data = data.get("posts", []) if isinstance(data, dict) else []
        if not posts_data:
            raise ProviderError("The model returned no usable posts. Try again or switch provider.")

        saved: List[SocialPost] = []
        for pd in posts_data:
            saved.append(await self.posts.add(SocialPost(
                workspace_id=workspace_id,
                project_id=project_id,
                platform=platform,
                topic=topic,
                hook=pd.get("hook"),
                caption=pd.get("caption", ""),
                hashtags=pd.get("hashtags", []) or [],
                cta=pd.get("cta"),
                image_prompt=pd.get("image_prompt"),
                provider=result.provider,
            )))
        return saved

    async def list(self, workspace_id: str, project_id: str, platform=None) -> List[SocialPost]:
        await self.projects.get_scoped(workspace_id, project_id)
        return await self.posts.list_for_project(project_id, platform)
