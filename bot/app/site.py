"""The website's address, asked from the backend once it is up (for link buttons)."""

import logging

from app.api_client import ApiError, BackendClient

logger = logging.getLogger(__name__)


class SiteInfo:
    """`url` stays None until the backend has answered; screens then simply have no link button."""

    def __init__(self, url: str | None = None) -> None:
        self.url = url

    async def refresh(self, api: BackendClient) -> None:
        if self.url is None:
            try:
                self.url = await api.site_url()
            except ApiError as exc:
                logger.info("website address not known yet: %s", exc.kind)
