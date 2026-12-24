from dataclasses import dataclass
from functools import cached_property
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .minecraft import Status

MAX_MESSAGE_CHARS = 3000 - 1  # Reserve the newline after QQ's automatic mention.
WIDTH = 1000
MARGIN = 52
INNER_WIDTH = WIDTH - 2 * MARGIN
SCENE_HEIGHT = 344
SCENE_TEXT_WIDTH = 510
ADDRESS_LINE = 52
PLAYER_INDENT = 220
PLAYER_LINE = 54
BACKGROUND = "#0b1930"
HEADER = "#122749"
WHITE = "#f5faff"
MUTED = "#b6d3f1"
HEART, BROKEN_HEART, PEOPLE, SIGNAL, STAR = range(5)


@dataclass(frozen=True)
class ServerCard:
    name: str
    address: str
    status: Status | None

    @property
    def player_note(self) -> str:
        if not self.status or not self.status.online:
            return "暂无玩家"
        if not self.status.players:
            return "未公开"
        if len(self.status.players) < self.status.online:
            return f"（仅显示 {len(self.status.players)} 人）"
        return ""

    @property
    def summary(self) -> str:
        status = self.status
        if status is None:
            return f"⚪ {self.name} · 暂无响应\n{self.address}"
        return f"🟢 {self.name} · {status.online}/{status.maximum} 人 · {status.latency_ms} ms\n{self.address}"

    @property
    def text(self) -> str:
        if not self.status:
            return self.summary
        return f"{self.summary}\n玩家 ID：{'、'.join(self.status.players)}{self.player_note}"


@dataclass(frozen=True)
class Panel:
    cards: tuple[ServerCard, ...]

    @property
    def full_text(self) -> str:
        return "\n\n".join(card.text for card in self.cards)

    @property
    def text(self) -> str:
        text = self.full_text
        if len(text) <= MAX_MESSAGE_CHARS:
            return text
        return "\n\n".join(card.summary for card in self.cards) + "\n文字回复过长，已省略玩家 ID。"

    @cached_property
    def png(self) -> bytes:
        with Image.open(Path(__file__).with_name("icons.png")) as icons:
            rows = [draw_card(card, icons, index == 0) for index, card in enumerate(self.cards)]
        image = Image.new("RGB", (WIDTH, sum(row.height for row in rows)), BACKGROUND)
        y = 0
        for row in rows:
            image.paste(row, (0, y))
            y += row.height
        output = BytesIO()
        image.save(output, "PNG")
        return output.getvalue()


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    weight = "Bold" if bold else "Regular"
    path = Path(f"/usr/share/fonts/opentype/noto/NotoSansCJK-{weight}.ttc")
    if path.exists():
        return ImageFont.truetype(path, size, index=2)  # Simplified Chinese
    return ImageFont.truetype("/System/Library/Fonts/Hiragino Sans GB.ttc", size, index=2 if bold else 0)


def wrap(items: str | list[str], face: ImageFont.FreeTypeFont, separator: str) -> list[str]:
    lines = []
    line = ""
    for item in items:
        candidate = f"{line}{separator}{item}" if line else item
        if face.getlength(candidate) > INNER_WIDTH:
            lines.append(line)
            line = item
        else:
            line = candidate
    return [*lines, line]


def icon(image: Image.Image, icons: Image.Image, index: int, x: int, y: int, size: int = 48) -> None:
    sprite = icons.crop((12 * index, 0, 12 * (index + 1), 12)).resize((size, size), Image.Resampling.NEAREST)
    image.paste(sprite, (x, y - size // 2), sprite)


def draw_metrics(image: Image.Image, icons: Image.Image, status: Status, y: int) -> None:
    draw = ImageDraw.Draw(image)
    value, unit = font(54, True), font(38)
    count, capacity, delay = str(status.online), f" / {status.maximum} 人", str(status.latency_ms)
    if value.getlength(count + delay) + unit.getlength(capacity + " ms") > INNER_WIDTH - 188:
        value, unit = font(36, True), font(30)
    icon(image, icons, PEOPLE, MARGIN, y)
    x = MARGIN + 66
    draw.text((x, y), count, WHITE, value, anchor="lm")
    x += round(value.getlength(count))
    draw.text((x, y + 4), capacity, MUTED, unit, anchor="lm")
    x += round(unit.getlength(capacity)) + 58
    icon(image, icons, SIGNAL, x, y)
    x += 64
    draw.text((x, y), delay, WHITE, value, anchor="lm")
    draw.text((x + value.getlength(delay), y + 4), " ms", MUTED, unit, anchor="lm")


def player_lines(card: ServerCard, face: ImageFont.FreeTypeFont) -> list[str]:
    if not card.status:
        return []
    items = list(card.status.players)
    if card.player_note:
        items.append(card.player_note)
    lines = wrap(items, face, "   ")
    if len(lines) > 1 or face.getlength(lines[0]) > 510:
        lines.insert(0, "")  # Keep long lists clear of the 玩家 ID label and wordmark.
    return lines


def draw_scene(image: Image.Image, wide: bool) -> None:
    with Image.open(Path(__file__).with_name("lake.png")) as scene:
        sky = scene.resize((WIDTH, SCENE_HEIGHT), Image.Resampling.NEAREST)
    if wide:
        sky = Image.blend(sky, Image.new("RGB", sky.size, HEADER), 0.72)
    image.paste(sky, (0, 0))


def draw_card(card: ServerCard, icons: Image.Image, first: bool) -> Image.Image:
    status = card.status
    title, label, body = font(66, True), font(34, True), font(40)
    state = "在线" if status else "暂无响应"
    state_width = 88 + label.getlength(state)
    name_width = title.getlength(card.name)
    if name_width + state_width > INNER_WIDTH:
        title = font(int(title.size * (INNER_WIDTH - state_width) / name_width), True)
    addresses = wrap(card.address, body, "")
    height = SCENE_HEIGHT if first else (300 if status else 210)
    height += ADDRESS_LINE * (len(addresses) - 1)
    players, player_font, spacing = player_lines(card, body), body, PLAYER_LINE
    if len(players) > 10:
        # Fit two full 16-character IDs per line even with wide letters.
        player_font, spacing = font(26), 38
        players = player_lines(card, player_font)
    footer = 108 + spacing * (len(players) - 1) if players else 0
    image = Image.new("RGB", (WIDTH, height + footer), BACKGROUND)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, WIDTH, height - 3), HEADER)
    if first:
        wide = max(name_width + state_width, body.getlength(card.address)) > SCENE_TEXT_WIDTH
        draw_scene(image, wide or bool(status and status.maximum > 9999))
    y = 80 if first else 65
    draw.text((MARGIN, y), card.name, WHITE, title, anchor="lm")
    x = MARGIN + round(title.getlength(card.name)) + 30
    icon(image, icons, HEART if status else BROKEN_HEART, x, y, 36)
    draw.text((x + 48, y), state, "#79f1c5" if status else "#ffbb8c", label, anchor="lm")
    for address in addresses:
        draw.text((MARGIN, y + 86), address, MUTED, body, anchor="lm")
        y += ADDRESS_LINE
    if status:
        draw_metrics(image, icons, status, height - 78)
        y = height + 50
        draw.text((MARGIN, y), "玩家 ID", MUTED, label, anchor="lm")
        for index, line in enumerate(players):
            x = MARGIN if index else PLAYER_INDENT
            draw.text((x, y + index * spacing), line, WHITE, player_font, anchor="lm")
    if first:
        y = height + 50 if status else height - 76
        x = WIDTH - MARGIN if status else MARGIN + 160
        draw.text((x, y), "Caelia", "#91afd3", label, anchor="rm")
        icon(image, icons, STAR, x - round(label.getlength("Caelia")) - 48, y, 36)
    return image
