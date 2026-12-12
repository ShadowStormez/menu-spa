import re
import httpx
from typing import Any
from urllib.parse import quote
from bot.config import settings


def parse_double_price(price: int) -> tuple[int, int] | None:
    """Parse double-encoded price (e.g., 240270 -> 240, 270). Returns None if not double-priced."""
    price_str = str(price)
    if len(price_str) == 6:
        return int(price_str[:3]), int(price_str[3:])
    if len(price_str) == 5:
        return int(price_str[:2]), int(price_str[2:])
    return None


def encode_double_price(price_70_30: int, price_100: int) -> int:
    """Encode two prices into double-price format."""
    return int(f"{price_70_30}{price_100}")


FLAVOR_PRICING_PATTERN = re.compile(
    r'if\s+\(flavor\s*&&\s*flavor\s*!==\s*["\']هیچکدوم["\']\)\s*\{[\s\S]*?^\s*\}\s*(?=^\s*[^\s}])',
    re.MULTILINE
)


FLAVOR_SURCHARGE_PATTERN = re.compile(
    r'itemName\.includes\(["\']([^"\']+)["\']\)\s*\{[\s\S]*?if\s+\(flavor\s*==\s*["\']([^"\']+)["\']\)\s*\{[\s\S]*?selectedPrice\s*=\s*String\(Number\(selectedPrice\)\s*\+\s*(\d+)\)',
    re.MULTILINE
)


ITEM_FLAVOR_PATTERN = re.compile(
    r'itemName\.includes\(["\']([^"\']+)["\']\)\s*\{([\s\S]*?)(?=\s*\}\s*else|\s*\}\s*$)',
    re.MULTILINE
)


class HamGitPricing:
    def __init__(self) -> None:
        self.base_url = settings.hamgit_base_url
        self.project_path = settings.hamgit_project_path
        self.branch = settings.hamgit_branch
        self.file_path = settings.hamgit_pricing_file
        self.access_token = settings.hamgit_access_token
        self._client: httpx.AsyncClient | None = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            headers = {}
            if self.access_token:
                headers["PRIVATE-TOKEN"] = self.access_token
                headers["Authorization"] = f"Bearer {self.access_token}"
            self._client = httpx.AsyncClient(base_url=self.base_url, headers=headers, timeout=30.0)
        return self._client

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None

    def _file_url(self) -> str:
        encoded_path = quote(self.project_path, safe="")
        return f"/projects/{encoded_path}/repository/files/{quote(self.file_path, safe='')}/raw"

    async def get_file_content(self) -> str:
        params = {"ref": self.branch}
        resp = await self.client.get(self._file_url(), params=params)
        resp.raise_for_status()
        return resp.text

    async def get_file_sha(self) -> str:
        encoded_path = quote(self.project_path, safe="")
        url = f"/projects/{encoded_path}/repository/files/{quote(self.file_path, safe='')}"
        params = {"ref": self.branch}
        resp = await self.client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()
        return data.get("last_commit_id", "")

    def parse_pricing(self, content: str) -> dict[str, dict[str, int]]:
        pricing: dict[str, dict[str, int]] = {}

        match = FLAVOR_PRICING_PATTERN.search(content)
        if not match:
            return pricing

        block = match.group(0)

        item_pattern = re.compile(r'itemName\.includes\(["\']([^"\']+)["\']\)', re.MULTILINE)
        for item_match in item_pattern.finditer(block):
            item_name = item_match.group(1)
            idx = item_match.end()
            item_block = block[idx:idx+500]

            surcharges: dict[str, int] = {}

            flavor_matches = re.finditer(r"if\s+\(flavor\s*==\s*['\"]([^'\"]+)['\"]\)\s*\{[\s\S]*?selectedPrice\s*=\s*String\(Number\(selectedPrice\)\s*\+\s*(\d+)\)", item_block)
            for fm in flavor_matches:
                flavor = fm.group(1)
                amount = int(fm.group(2))
                surcharges[flavor] = amount

            # Check for else branch after flavor check (e.g., hot chocolate cookie)
            else_match = re.search(r'}\s*else\s*\{[\s\S]*?selectedPrice\s*=\s*String\(Number\(selectedPrice\)\s*\+\s*(\d+)\)', item_block)
            if else_match:
                amount = int(else_match.group(1))
                if item_name == "هات چاکلت":
                    surcharges["کوکی"] = amount
                else:
                    surcharges["دیگر"] = amount

            direct_match = re.search(r'selectedPrice\s*=\s*String\(Number\(selectedPrice\)\s*\+\s*(\d+)\)', item_block)
            if direct_match and not surcharges:
                amount = int(direct_match.group(1))
                surcharges["همه طعم‌ها"] = amount

            if surcharges:
                pricing[item_name] = surcharges

        return pricing

    def update_pricing_in_content(self, content: str, new_pricing: dict[str, dict[str, int]]) -> str:
        # Build a flat list of replacements in order they appear in the file
        replacements = []
        
        for item_name, surcharges in new_pricing.items():
            if item_name == "هات چاکلت":
                # هات چاکلت has فندق first, then کوکی in else
                if "فندق" in surcharges:
                    replacements.append(("فندق", surcharges["فندق"]))
                if "کوکی" in surcharges:
                    replacements.append(("کوکی", surcharges["کوکی"]))
            elif item_name == "لاته":
                if "همه طعم‌ها" in surcharges:
                    replacements.append(("لاته_همه", surcharges["همه طعم‌ها"]))
        
        # Apply replacements in order of appearance
        for key, amount in replacements:
            pattern = re.compile(
                r'(selectedPrice\s*=\s*String\(Number\(selectedPrice\)\s*\+\s*)(\d+)(\))',
                re.MULTILINE
            )
            # Find the nth match and replace
            matches = list(pattern.finditer(content))
            if key == "فندق" and len(matches) >= 1:
                m = matches[0]
                content = content[:m.start(2)] + str(amount) + content[m.end(2):]
            elif key == "کوکی" and len(matches) >= 2:
                m = matches[1]
                content = content[:m.start(2)] + str(amount) + content[m.end(2):]
            elif key == "لاته_همه" and len(matches) >= 3:
                m = matches[2]
                content = content[:m.start(2)] + str(amount) + content[m.end(2):]
        
        return content

    async def update_file(self, new_content: str, commit_sha: str, commit_message: str) -> dict[str, Any]:
        encoded_path = quote(self.project_path, safe="")
        url = f"/projects/{encoded_path}/repository/files/{quote(self.file_path, safe='')}"
        payload = {
            "branch": self.branch,
            "content": new_content,
            "commit_message": commit_message,
            "last_commit_sha": commit_sha
        }
        resp = await self.client.put(url, json=payload)
        resp.raise_for_status()
        return resp.json()

    async def fetch_and_parse(self) -> dict[str, dict[str, int]]:
        content = await self.get_file_content()
        return self.parse_pricing(content)

    async def update_pricing(self, new_pricing: dict[str, dict[str, int]]) -> None:
        content = await self.get_file_content()
        new_content = self.update_pricing_in_content(content, new_pricing)
        sha = await self.get_file_sha()
        await self.update_file(new_content, sha, "chore: update flavor pricing via bot")


hamgit_pricing = HamGitPricing()