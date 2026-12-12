import httpx
from typing import Any
from bot.config import settings


class MenyouAPI:
    def __init__(self) -> None:
        self.base_url = settings.menyou_api_base_url
        self.restaurant_id = settings.menyou_restaurant_id
        self.api_token = settings.menyou_api_token
        self._client: httpx.AsyncClient | None = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            headers = {}
            if self.api_token:
                headers["Authorization"] = f"Bearer {self.api_token}"
            self._client = httpx.AsyncClient(base_url=self.base_url, headers=headers, timeout=30.0)
        return self._client

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None

    def _restaurant_path(self, path: str) -> str:
        return f"/restaurants/{self.restaurant_id}{path}"

    async def get_all_menus(self) -> list[dict[str, Any]]:
        resp = await self.client.get(self._restaurant_path("/all_menus"))
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, dict) and "data" in data:
            return data["data"]
        if isinstance(data, list):
            return data
        return []

    async def get_menu_items(self, menu_id: str) -> list[dict[str, Any]]:
        menus = await self.get_all_menus()
        for menu in menus:
            if menu.get("id") == menu_id or menu.get("_id") == menu_id:
                return menu.get("items", [])
        return []

    async def get_item(self, item_id: str) -> dict[str, Any]:
        menus = await self.get_all_menus()
        for menu in menus:
            for item in menu.get("items", []):
                if item.get("id") == item_id or item.get("_id") == item_id:
                    item["menuId"] = menu.get("id") or menu.get("_id")
                    return item
        raise ValueError(f"Item {item_id} not found")

    async def update_item(self, item_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        item = await self.get_item(item_id)
        menu_id = item["menuId"]
        payload = {**item, **updates}
        resp = await self.client.patch(
            self._restaurant_path(f"/menu/{menu_id}/item/{item_id}"),
            json=payload
        )
        resp.raise_for_status()
        return resp.json()

    async def delete_item(self, item_id: str) -> None:
        item = await self.get_item(item_id)
        menu_id = item["menuId"]
        resp = await self.client.delete(
            self._restaurant_path(f"/menu/{menu_id}/item/{item_id}")
        )
        resp.raise_for_status()

    async def add_item(
        self,
        menu_id: str,
        name: str,
        description: str,
        price: int,
        number: int = 0,
        calories: int = 0,
        logo_ids: list[str] | None = None
    ) -> dict[str, Any]:
        payload = {
            "menuId": menu_id,
            "name": name,
            "description": description,
            "price": price,
            "number": number,
            "calories": calories,
            "logoIds": logo_ids or ["", ""]
        }
        resp = await self.client.post(
            self._restaurant_path(f"/menu/{menu_id}/item"),
            json=payload
        )
        resp.raise_for_status()
        return resp.json()

    async def upload_image(self, file_bytes: bytes, filename: str = "image.jpg") -> str:
        files = {"file": (filename, file_bytes, "image/jpeg")}
        resp = await self.client.post(
            "/documents/upload",
            files=files
        )
        resp.raise_for_status()
        data = resp.json()
        return data["data"]["id"]

    async def update_item_image(self, item_id: str, document_id: str) -> dict[str, Any]:
        item = await self.get_item(item_id)
        logo_ids = list(item.get("logoIds") or ["", "", ""])
        logo_ids[0] = document_id
        return await self.update_item(item_id, {"logoIds": logo_ids})


menyou_api = MenyouAPI()