"""Native image fallback that works with scripting completely disabled."""
from html import escape
from urllib.parse import quote

IMAGE_UNAVAILABLE = {
    "zh": "图片暂不可用", "en": "Image unavailable", "ja": "画像を表示できません",
    "ko": "이미지를 사용할 수 없습니다", "es": "Imagen no disponible",
    "fr": "Image indisponible", "de": "Bild nicht verfügbar",
}


def resilient_image(src, alt="", *, lang="en", width=720, height=1080):
    # Unlike img/onerror or picture, object renders its children when a selected
    # resource is missing OR undecodable. No event handler or script is required.
    label = IMAGE_UNAVAILABLE.get(lang, IMAGE_UNAVAILABLE["en"])
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           f'viewBox="0 0 {width} {height}"><rect width="100%" height="100%" rx="12" fill="#142039"/>'
           f'<path d="M {width*.5} {height*.2} L {width*.67} {height*.4} '
           f'L {width*.5} {height*.6} L {width*.33} {height*.4} Z" fill="none" stroke="#bd9b61"/>'
           f'<text x="50%" y="75%" text-anchor="middle" fill="#f1dfb5" font-family="sans-serif" '
           f'font-size="{width * .045}">{escape(label)}</text></svg>')
    fallback = "data:image/svg+xml;charset=utf-8," + quote(svg)
    return (f'<object class="resilient-image" type="image/webp" data="{escape(src, quote=True)}" '
            f'width="{width}" height="{height}" role="img" aria-label="{escape(alt or label, quote=True)}" '
            'tabindex="-1" style="pointer-events:none">'
            f'<img src="{fallback}" width="{width}" height="{height}" '
            f'alt="{escape((alt + " — " if alt else "") + label, quote=True)}"></object>')
