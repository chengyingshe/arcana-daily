"""Shared public HTML metadata and navigation; no account data is rendered here."""
import html
import json
from app.i18n import SUPPORTED_LANGS

SITE_URL = 'https://tarot.maxime-she.site'
BRAND_IMAGE = SITE_URL + '/assets/brand/og.png'
# Existing configured operator contact, not an invented legal entity.
CONTACT_EMAIL = 'maximeshe@163.com'
REFUND_LABELS = {'zh': '退款与取消政策', 'en': 'Refund Policy'}
LABELS = {
 'zh': ['首页','牌义','概率公示','排行榜','连接 Agent','隐私政策','服务条款','图鉴','登录','去抽牌','登录查看拥有状态','语言'],
 'en': ['Home','Card meanings','Draw odds','Leaderboard','Connect your agent','Privacy policy','Terms of service','Collection','Sign in','Draw a card','Sign in to view ownership','Language'],
 'ja': ['ホーム','カードの意味','提供割合','ランキング','Agent 接続','プライバシーポリシー','利用規約','コレクション','ログイン','カードを引く','ログインして所持状況を確認','言語'],
 'ko': ['홈','카드 의미','확률 안내','순위','Agent 연결','개인정보 처리방침','이용약관','컬렉션','로그인','카드 뽑기','로그인하여 보유 상태 확인','언어'],
 'es': ['Inicio','Significados','Probabilidades','Clasificación','Conectar agente','Política de privacidad','Términos del servicio','Colección','Iniciar sesión','Sacar una carta','Inicia sesión para ver tu colección','Idioma'],
 'fr': ['Accueil','Significations','Probabilités','Classement','Connecter un agent','Confidentialité','Conditions d’utilisation','Collection','Connexion','Tirer une carte','Connectez-vous pour voir vos cartes','Langue'],
 'de': ['Startseite','Kartenbedeutungen','Wahrscheinlichkeiten','Rangliste','Agent verbinden','Datenschutzerklärung','Nutzungsbedingungen','Sammlung','Anmelden','Karte ziehen','Anmelden, um Kartenbesitz zu sehen','Sprache'],
}
PATHS = ['/', '/cards', '/odds', '/leaderboard', '/connect', '/privacy', '/terms', '/mine', '/login']
DESCRIPTIONS = {
 'zh': '每日一牌、今日之牌与三牌反思。探索塔罗牌义与 AI 生成内容，仅供娱乐与自我反思，不作预测。',
 'en': 'Daily cards, personal day cards and three-card reflection. Explore tarot meanings and AI-generated content for entertainment and self-reflection, not prediction.',
 'ja': '毎日のカード、今日のオリジナルカードと3枚の振り返り。タロットの意味とAI生成コンテンツを、予言ではなく娯楽と自己省察に。',
 'ko': '매일의 카드, 나만의 오늘 카드와 세 장 성찰. 타로 의미와 AI 생성 콘텐츠는 예측이 아닌 오락과 자기 성찰을 위한 것입니다.',
 'es': 'Carta diaria, carta personal del día y reflexión con tres cartas. Significados del tarot y contenido de IA para entretenimiento y reflexión, no predicciones.',
 'fr': 'Carte quotidienne, carte personnelle du jour et réflexion à trois cartes. Tarot et contenu généré par IA pour le divertissement et la réflexion, sans prédiction.',
 'de': 'Tageskarte, persönliche Tageskarte und Drei-Karten-Reflexion. Tarot und KI-Inhalte zur Unterhaltung und Selbstreflexion, nicht zur Vorhersage.',
}
RARITIES = {
 'zh': ['普通','精良','稀有','史诗','传说','隐藏'], 'en': ['Common','Uncommon','Rare','Epic','Legendary','Hidden'],
 'ja': ['コモン','アンコモン','レア','エピック','レジェンダリー','隠し'], 'ko': ['일반','고급','희귀','영웅','전설','숨김'],
 'es': ['Común','Poco común','Rara','Épica','Legendaria','Oculta'], 'fr': ['Commune','Peu commune','Rare','Épique','Légendaire','Cachée'],
 'de': ['Gewöhnlich','Ungewöhnlich','Selten','Episch','Legendär','Verborgen'],
}
CHROME_STYLE = '''header{display:flex;flex-wrap:wrap;gap:16px;align-items:center;justify-content:space-between;padding:14px max(16px,5vw);border-bottom:1px solid #ffffff18;background:#050817}header nav,footer{display:flex;flex-wrap:wrap;gap:16px;align-items:center}header a,footer a{display:inline-flex;align-items:center;min-height:40px;text-decoration:none}.logo{font:22px Georgia,serif;color:#e6c36a}select,.cta{background:#111a36;border:1px solid #b59650;border-radius:8px;color:#f7e7b1;padding:8px 12px;min-height:40px;max-width:100%}footer{padding:24px max(16px,5vw);border-top:1px solid #ffffff18;font-size:14px}.cta{display:inline-flex;align-items:center;text-decoration:none;margin:12px 0}.rarity{display:inline-block;border:1px solid currentColor;border-radius:20px;padding:3px 12px}.rarity-common{color:#a9b6cd}.rarity-uncommon{color:#7fcea5}.rarity-rare{color:#82b9ff}.rarity-epic{color:#c4a0ff}.rarity-legendary{color:#e6c36a}.rarity-hidden{color:#ffa8d3}.legal{max-width:800px}.legal p{overflow-wrap:anywhere}@media(max-width:650px){header nav{gap:10px;font-size:13px}}'''

def alternate_head(path):
    return ''.join(f'<link rel="alternate" hreflang="{code}" href="{SITE_URL}{path}?lang={code}">' for code in SUPPORTED_LANGS) + f'<link rel="alternate" hreflang="x-default" href="{SITE_URL}{path}?lang=en">'

def jsonld(value):
    return '<script type="application/ld+json">' + json.dumps(value, ensure_ascii=False).replace('<', '\\u003c') + '</script>'

def metadata(title, description, path, lang, image=None, structured=None):
    e = html.escape
    image = image or BRAND_IMAGE
    canonical = f'{SITE_URL}{path}?lang={lang}'
    out = f'<title>{e(title)}</title><meta name="description" content="{e(description, quote=True)}"><link rel="canonical" href="{e(canonical, quote=True)}">'
    for key, value in {'title':title,'description':description,'image':image,'type':'article' if path.startswith('/cards/') else 'website','url':canonical,'site_name':'Arcana Daily'}.items():
        out += f'<meta property="og:{key}" content="{e(value, quote=True)}">'
    for key, value in {'card':'summary_large_image','title':title,'description':description,'image':image}.items():
        out += f'<meta name="twitter:{key}" content="{e(value, quote=True)}">'
    if image == BRAND_IMAGE:
        out += '<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">'
    out += alternate_head(path)
    if structured:
        out += jsonld(structured)
    return out

def page_metadata(path, lang):
    label = LABELS[lang][PATHS.index(path)] if path in PATHS else LABELS[lang][0]
    if path == '/refund':
        label = REFUND_LABELS.get(lang, REFUND_LABELS['en'])
    title = f'{label} | Arcana Daily'
    description = f'{label} — {DESCRIPTIONS[lang]}'
    structured = None
    if path == '/':
        structured = {'@context':'https://schema.org','@graph':[
            {'@type':'WebSite','name':'Arcana Daily','url':SITE_URL+'/?lang='+lang,'inLanguage':lang,'description':description},
            {'@type':'WebApplication','name':'Arcana Daily','url':SITE_URL,'applicationCategory':'EntertainmentApplication','operatingSystem':'Web','inLanguage':lang,'description':description}]}
    return metadata(title, description, path, lang, structured=structured)

def chrome(body, path, lang):
    labels = LABELS[lang]
    link = lambda i: f'<a href="{PATHS[i]}?lang={lang}">{labels[i]}</a>'
    names = {'zh':'中文','en':'English','ja':'日本語','ko':'한국어','es':'Español','fr':'Français','de':'Deutsch'}
    options = ''.join(f'<option value="{code}"'+(' selected' if code == lang else '')+f'>{names[code]}</option>' for code in SUPPORTED_LANGS)
    selector = f'<form action="{html.escape(path, quote=True)}" method="get"><label>{labels[11]} <select name="lang" aria-label="{labels[11]}" onchange="localStorage.setItem(\'lang\',this.value);this.form.submit()">{options}</select></label><noscript><button type="submit">OK</button></noscript></form>'
    return f'<header><a class="logo" href="/?lang={lang}">Arcana Daily</a><nav>{"".join(link(i) for i in [0,1,7,3,4,8])}</nav>{selector}</header><main>{body}</main><footer>{"".join(link(i) for i in [5,6,2])}<a href="/refund?lang={lang}">{REFUND_LABELS.get(lang, REFUND_LABELS["en"])}</a><a href="mailto:{html.escape(CONTACT_EMAIL, quote=True)}">{html.escape(CONTACT_EMAIL)}</a></footer>'

def rarity_badge(rarity, lang):
    kinds = ['common','uncommon','rare','epic','legendary','hidden']
    if rarity not in kinds:
        return ''
    return f'<span class="rarity rarity-{rarity}">{RARITIES[lang][kinds.index(rarity)]}</span>'
