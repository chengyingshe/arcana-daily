"""Shared public HTML metadata and navigation; no account data is rendered here."""
import html
import json
from pathlib import Path
from app.i18n import SUPPORTED_LANGS

SITE_URL = 'https://tarot.maxime-she.site'
BRAND_IMAGE = SITE_URL + '/assets/brand/og.png'
# Existing configured operator contact, not an invented legal entity.
CONTACT_EMAIL = 'maximeshe@163.com'
REFUND_LABELS = {'zh': '退款与取消政策', 'en': 'Refund Policy'}
LABELS = {
 'zh': ['首页','牌义','概率公示','排行榜','连接 Agent','隐私政策','服务条款','图鉴','登录','去抽牌','登录查看拥有状态','语言','价格'],
 'en': ['Home','Card meanings','Draw odds','Leaderboard','Connect your agent','Privacy policy','Terms of service','Collection','Sign in','Draw a card','Sign in to view ownership','Language','Pricing'],
 'ja': ['ホーム','カードの意味','提供割合','ランキング','Agent 接続','プライバシーポリシー','利用規約','コレクション','ログイン','カードを引く','ログインして所持状況を確認','言語','料金'],
 'ko': ['홈','카드 의미','확률 안내','순위','Agent 연결','개인정보 처리방침','이용약관','컬렉션','로그인','카드 뽑기','로그인하여 보유 상태 확인','언어','요금'],
 'es': ['Inicio','Significados','Probabilidades','Clasificación','Conectar agente','Política de privacidad','Términos del servicio','Colección','Iniciar sesión','Sacar una carta','Inicia sesión para ver tu colección','Idioma','Precios'],
 'fr': ['Accueil','Significations','Probabilités','Classement','Connecter un agent','Confidentialité','Conditions d’utilisation','Collection','Connexion','Tirer une carte','Connectez-vous pour voir vos cartes','Langue','Tarifs'],
 'de': ['Startseite','Kartenbedeutungen','Wahrscheinlichkeiten','Rangliste','Agent verbinden','Datenschutzerklärung','Nutzungsbedingungen','Sammlung','Anmelden','Karte ziehen','Anmelden, um Kartenbesitz zu sehen','Sprache','Preise'],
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
PRICING_COPY = {
 'en': {'title':'Pricing','intro':'Choose the way you want to reflect with Arcana Daily. Free is available to everyone; Pro is US$9.99/month.','free':'Free','pro':'Pro','price':'US$9.99/month','monthly':'Billed monthly','free_limits':'One daily card free · Personal day card: 1/day · Three-card reflection: 3/day · Guests: 3 total uses','pro_benefits':'Unlimited personal day cards and three-card reflections · Foil chance 20% · Rare/Epic guarantees 12/40 · Stardust ×2','cancel':'Cancel renewal anytime; Pro stays active until the current billing period ends.','faq':'Frequently asked questions','cancel_q':'How do I cancel?','cancel_a':'Open the Current plan section of your profile and choose Cancel subscription. Pro stays active until the end of the paid period, and you won’t be charged for another period.','refund_q':'What is the refund policy?','refund_a':'Verified duplicate or erroneous charges are refunded in full. Approved refunds usually arrive in 5–10 business days. See the Refund Policy for details.','contact':'Questions? Contact maximeshe@163.com.'},
 'zh': {'title':'价格方案','intro':'选择适合你的反思方式。免费版人人可用；Pro 每月 US$9.99。','free':'免费版','pro':'Pro','price':'US$9.99/月','monthly':'按月计费','free_limits':'每日一牌免费 · 今日之牌 1 次/天 · 三牌反思 3 次/天 · 游客合计 3 次','pro_benefits':'不限次抽取 · 闪卡概率 20% · 稀有/史诗保底 12/40 · 星尘 ×2','cancel':'可随时取消续费，Pro 权益保留至当前计费周期结束。','faq':'常见问题','cancel_q':'如何取消？','cancel_a':'在个人页的「当前方案」中选择「取消订阅」。取消后不再续费，Pro 权益保留至已付周期结束。','refund_q':'退款政策是什么？','refund_a':'核实后的重复收费或账单错误将全额退款，批准的退款通常在 5–10 个工作日到账。详情请见退款与取消政策。','contact':'有疑问？请联系 maximeshe@163.com。'},
 'ja': {'title':'料金','intro':'Arcana Dailyの楽しみ方を選べます。無料版は誰でも利用でき、Proは月額US$9.99です。','free':'無料','pro':'Pro','price':'US$9.99/月','monthly':'月額請求','free_limits':'毎日のカード無料・今日のカード1日1回・3枚引き1日3回・ゲスト合計3回','pro_benefits':'無制限・フォイル20%・レア/エピック保証12/40・スターダスト×2','cancel':'自動更新はいつでも解約でき、現在の請求期間が終了するまでProをご利用いただけます。','faq':'よくある質問','cancel_q':'解約方法は？','cancel_a':'プロフィールの「現在のプラン」で「購読を解約」を選択してください。自動更新は停止し、支払い済み期間が終了するまでProをご利用いただけます。','refund_q':'返金ポリシーは？','refund_a':'重複または誤請求は確認後に全額返金します。詳細は返金ポリシーをご覧ください。','contact':'お問い合わせ：maximeshe@163.com'},
 'ko': {'title':'요금제','intro':'Arcana Daily 이용 방식을 선택하세요. 무료 이용과 Pro 월 US$9.99를 제공합니다.','free':'무료','pro':'Pro','price':'월 US$9.99','monthly':'월별 결제','free_limits':'매일 카드 무료 · 오늘의 카드 하루 1회 · 세 장 하루 3회 · 게스트 총 3회','pro_benefits':'무제한 이용 · 포일 20% · 희귀/영웅 보장 12/40 · 스타더스트 ×2','cancel':'언제든지 갱신을 취소할 수 있으며 현재 결제 기간이 끝날 때까지 Pro를 이용할 수 있습니다.','faq':'자주 묻는 질문','cancel_q':'어떻게 취소하나요?','cancel_a':'프로필의 ‘현재 요금제’에서 ‘구독 취소’를 선택하세요. 갱신이 중단되며 결제한 기간이 끝날 때까지 Pro를 이용할 수 있습니다.','refund_q':'환불 정책은?','refund_a':'중복 또는 잘못된 결제는 확인 후 전액 환불합니다. 자세한 내용은 환불 정책을 확인하세요.','contact':'문의: maximeshe@163.com'},
 'es': {'title':'Precios','intro':'Elige cómo reflexionar con Arcana Daily. Gratis para todos; Pro cuesta US$9.99 al mes.','free':'Gratis','pro':'Pro','price':'US$9.99/mes','monthly':'Facturación mensual','free_limits':'Una carta diaria gratis · Carta del día: 1/día · Tirada triple: 3/día · Invitados: 3 usos totales','pro_benefits':'Tiradas ilimitadas · Foil 20% · Garantías rara/épica 12/40 · Polvo estelar ×2','cancel':'Cancela la renovación en cualquier momento y conserva Pro hasta el final del periodo de facturación actual.','faq':'Preguntas frecuentes','cancel_q':'¿Cómo cancelo?','cancel_a':'En tu perfil, abre «Plan actual» y selecciona «Cancelar suscripción». No se renovará tu suscripción y conservarás Pro hasta el final del periodo pagado.','refund_q':'¿Cuál es la política de reembolso?','refund_a':'Los cargos duplicados o erróneos verificados se reembolsan íntegramente. Consulta la política para más detalles.','contact':'¿Preguntas? maximeshe@163.com'},
 'fr': {'title':'Tarifs','intro':'Choisissez votre manière de réfléchir avec Arcana Daily. Gratuit pour tous ; Pro coûte US$9.99/mois.','free':'Gratuit','pro':'Pro','price':'US$9.99/mois','monthly':'Facturation mensuelle','free_limits':'Une carte quotidienne gratuite · Carte du jour : 1/jour · Tirage à trois cartes : 3/jour · Visiteurs : 3 utilisations au total','pro_benefits':'Tirages illimités · Foil 20 % · Garanties rare/épique 12/40 · Poussière d’étoile ×2','cancel':'Annulez le renouvellement à tout moment et conservez Pro jusqu’à la fin de la période de facturation en cours.','faq':'Questions fréquentes','cancel_q':'Comment résilier ?','cancel_a':'Dans votre profil, ouvrez « Formule actuelle » et choisissez « Résilier l’abonnement ». Votre abonnement ne sera pas renouvelé et Pro restera actif jusqu’à la fin de la période payée.','refund_q':'Quelle est la politique de remboursement ?','refund_a':'Les prélèvements erronés ou en double vérifiés sont intégralement remboursés. Consultez la politique pour les détails.','contact':'Questions ? maximeshe@163.com'},
 'de': {'title':'Preise','intro':'Wähle deine Art der Reflexion mit Arcana Daily. Kostenlos für alle; Pro kostet US$9.99/Monat.','free':'Kostenlos','pro':'Pro','price':'US$9.99/Monat','monthly':'Monatliche Abrechnung','free_limits':'Tägliche Karte kostenlos · Persönliche Tageskarte: 1/Tag · Drei-Karten-Reflexion: 3/Tag · Gäste: insgesamt 3 Nutzungen','pro_benefits':'Unbegrenzte Ziehungen · Foil 20% · Selten/Episch-Garantie 12/40 · Sternenstaub ×2','cancel':'Du kannst die Verlängerung jederzeit kündigen und Pro bis zum Ende des aktuellen Abrechnungszeitraums nutzen.','faq':'Häufige Fragen','cancel_q':'Wie kündige ich?','cancel_a':'Öffne in deinem Profil „Aktueller Plan“ und wähle „Abonnement kündigen“. Dein Abo wird nicht verlängert und Pro bleibt bis zum Ende des bezahlten Zeitraums aktiv.','refund_q':'Wie lautet die Erstattungsrichtlinie?','refund_a':'Bestätigte doppelte oder fehlerhafte Abbuchungen werden vollständig erstattet. Details stehen in der Erstattungsrichtlinie.','contact':'Fragen? maximeshe@163.com'},
}

def pricing_copy(lang):
    return PRICING_COPY.get(lang, PRICING_COPY['en'])

def pricing_body(lang):
    lang = lang if lang in PRICING_COPY else 'en'
    c = pricing_copy(lang)
    e = html.escape

    def benefits(key):
        return '<ul>' + ''.join(f'<li>{e(item.strip())}</li>' for item in c[key].replace('・', '·').split('·')) + '</ul>'

    refund_label = {'ja': '返金ポリシー', 'ko': '환불 정책', 'es': 'Política de reembolso',
                    'fr': 'Politique de remboursement', 'de': 'Erstattungsrichtlinie'}.get(lang, REFUND_LABELS.get(lang, REFUND_LABELS['en']))
    profile_label = {'en': 'Current plan', 'zh': '当前方案', 'ja': '現在のプラン', 'ko': '현재 요금제',
                     'es': 'Plan actual', 'fr': 'Formule actuelle', 'de': 'Aktueller Plan'}[lang]
    contact = e(c['contact']).replace(e(CONTACT_EMAIL), f'<a href="mailto:{e(CONTACT_EMAIL)}">{e(CONTACT_EMAIL)}</a>')
    return f'''<article class="pricing-page">
      <h1>{e(c['title'])}</h1><p class="pricing-intro">{e(c['intro'])}</p>
      <div class="pricing-grid">
        <section class="pricing-card"><h2>{e(c['free'])}</h2><p class="pricing-price">US$0</p>{benefits('free_limits')}</section>
        <section class="pricing-card pricing-pro"><h2>{e(c['pro'])}</h2><p class="pricing-price">{e(c['price'])}</p>
          <p>{e(c['monthly'])}</p>{benefits('pro_benefits')}<p>{e(c['cancel'])}</p></section>
      </div>
      <p><a href="/refund?lang={lang}">{e(refund_label)}</a> · <a href="/terms?lang={lang}">{e(LABELS[lang][6])}</a></p>
      <section class="pricing-faq"><h2>{e(c['faq'])}</h2>
        <h3>{e(c['cancel_q'])}</h3><p>{e(c['cancel_a'])} <a href="/profile?lang={lang}#plan">{e(profile_label)}</a></p>
        <h3>{e(c['refund_q'])}</h3><p>{e(c['refund_a'])}</p><p>{contact}</p>
      </section>
    </article>'''

RARITIES = {
 'zh': ['普通','精良','稀有','史诗','传说','隐藏'], 'en': ['Common','Uncommon','Rare','Epic','Legendary','Hidden'],
 'ja': ['コモン','アンコモン','レア','エピック','レジェンダリー','隠し'], 'ko': ['일반','고급','희귀','영웅','전설','숨김'],
 'es': ['Común','Poco común','Rara','Épica','Legendaria','Oculta'], 'fr': ['Commune','Peu commune','Rare','Épique','Légendaire','Cachée'],
 'de': ['Gewöhnlich','Ungewöhnlich','Selten','Episch','Legendär','Verborgen'],
}
CHROME_STYLE = '''header{display:flex;flex-wrap:wrap;gap:16px;align-items:center;justify-content:space-between;padding:14px max(16px,5vw);border-bottom:1px solid #ffffff18;background:#050817}header nav,footer{display:flex;flex-wrap:wrap;gap:16px;align-items:center}header a,footer a{display:inline-flex;align-items:center;min-height:40px;text-decoration:none}.logo{font:22px Georgia,serif;color:#e6c36a}select,.cta{background:#111a36;border:1px solid #b59650;border-radius:8px;color:#f7e7b1;padding:8px 12px;min-height:40px;max-width:100%}footer{padding:24px max(16px,5vw);border-top:1px solid #ffffff18;font-size:14px}.cta{display:inline-flex;align-items:center;text-decoration:none;margin:12px 0}.rarity{display:inline-block;border:1px solid currentColor;border-radius:20px;padding:3px 12px}.rarity-common{color:#a9b6cd}.rarity-uncommon{color:#7fcea5}.rarity-rare{color:#82b9ff}.rarity-epic{color:#c4a0ff}.rarity-legendary{color:#e6c36a}.rarity-hidden{color:#ffa8d3}.legal{max-width:800px}.legal p{overflow-wrap:anywhere}.pricing-page{max-width:900px;margin:0 auto;padding:48px 0 72px}.pricing-page h1{font-size:clamp(42px,7vw,68px);margin:8px 0}.pricing-intro{font-size:19px;color:#c0c3d0;max-width:700px}.pricing-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px;margin:32px 0}.pricing-card{padding:26px;border:1px solid #ffffff24;border-radius:18px;background:#0d142f}.pricing-pro{border-color:#d9b55d99;background:linear-gradient(145deg,#17203d,#0b1027)}.pricing-price{font:30px Georgia,serif;color:#e6c36a}.pricing-faq{max-width:700px;border-top:1px solid #ffffff18;padding-top:24px}.pricing-faq h3{color:#e6c36a}@media(max-width:650px){header nav{gap:10px;font-size:13px}.pricing-page{padding:24px 0 50px}.pricing-grid{grid-template-columns:1fr}}'''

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
    if path == '/pricing':
        copy = pricing_copy(lang)
        return metadata(f'{copy["title"]} | Arcana Daily', copy['intro'], path, lang)
    title = f'{label} | Arcana Daily'
    description = f'{label} — {DESCRIPTIONS[lang]}'
    structured = None
    if path == '/':
        structured = {'@context':'https://schema.org','@graph':[
            {'@type':'WebSite','name':'Arcana Daily','url':SITE_URL+'/?lang='+lang,'inLanguage':lang,'description':description},
            {'@type':'WebApplication','name':'Arcana Daily','url':SITE_URL,'applicationCategory':'EntertainmentApplication','operatingSystem':'Web','inLanguage':lang,'description':description}]}
    return metadata(title, description, path, lang, structured=structured)

_CHROME = json.loads((Path(__file__).resolve().parents[1] / 'frontend/src/site-chrome.json').read_text(encoding='utf-8'))


ICONS = {'home': 'm3 10 9-7 9 7v10H3z M9 20v-6h6v6', 'collection': 'M5 7h13v14H5z M8 3h13v14', 'ranking': 'M3 20v-6h5v6 M10 20V9h5v11 M17 20V4h4v16', 'profile': 'M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M4 21a8 8 0 0 1 16 0'}
PROFILE_LABELS = ['个人信息', 'Profile', 'プロフィール', '프로필', 'Perfil', 'Profil', 'Profil']

def chrome(body, path, lang, *, body_has_main=False):
    index = SUPPORTED_LANGS.index(lang)
    tr = lambda key: html.escape(_CHROME['copy'][key][index], quote=True)
    def link(url, label, attrs=''):
        return f'<a href="{url}?lang={lang}"{attrs}>{label}</a>'
    active = ('/cards' if path.startswith('/cards/') else '/' if (path in ('/day', '/day-card', '/spread', '/today') or path.startswith('/today/')) else path)
    nav = ''.join(link(url, tr(key), ' class="site-nav-link"' + (' aria-current="page"' if url == active else ''))
                  for url, key in _CHROME['links'])
    languages = ''.join(f'<li><a href="?lang={code}"' + (' aria-current="true"' if code == lang else '')
                        + f'>{html.escape(name)}</a></li>' for code, name in _CHROME['languages'].items())
    brand = link('/', f'<span>✦</span><b>Arcana Daily</b><small>{tr("logoSub")}</small>', ' class="logo"')
    toggle = (f'<button class="menu-toggle" type="button" aria-expanded="false" aria-label="{tr("menu")}" '
              'onclick="this.setAttribute(&quot;aria-expanded&quot;,this.nextElementSibling.classList.toggle(&quot;open&quot;))">☰</button>')
    language = (f'<details class="site-language"><summary aria-label="{tr("language")}">'
                f'{html.escape(_CHROME["languages"][lang])}</summary><ul>{languages}</ul></details>')
    options = ''.join(f'<option value="{code}"' + (' selected' if code == lang else '')
                      + f'>{html.escape(name)}</option>' for code, name in _CHROME['languages'].items())
    language += (f'<noscript><form method="get"><label>{tr("language")} '
                 f'<select name="lang">{options}</select></label><button type="submit">OK</button></form></noscript>')
    upgrade = f'<a class="nav-upgrade" href="/login?lang={lang}&amp;next=%2Fprofile%23plan">{tr("upgradePro")}</a>'
    account = link('/login', tr('signIn'), ' class="button small"')
    header = (f'<header>{brand}{toggle}<nav>{nav}<div class="billing-nav-slot">{upgrade}</div>'
              f'{language}<div class="auth-slot">{account}</div></nav></header>')
    footer_links = ' · '.join((link('/pricing', html.escape(pricing_copy(lang)['title'])),
                              *(link(url, tr(key)) for url, key in (('/odds','navOdds'),('/privacy','privacy'),('/terms','terms'),('/refund','refundPolicy'))),
                              f'<a href="mailto:{CONTACT_EMAIL}">{tr("contact")}</a>'))
    bottom_items = [('/', tr('navHome'), ICONS['home']), ('/mine', tr('navMine'), ICONS['collection']),
                    ('/leaderboard', tr('navLeaderboard'), ICONS['ranking']), ('/profile', html.escape(PROFILE_LABELS[index]), ICONS['profile'])]
    tabs = []
    for url, label, icon in bottom_items:
        current = ' aria-current="page"' if url == active else ''
        svg = f'<svg class="line-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="{icon}"/></svg>'
        tabs.append(link(url, f'{svg}<span>{label}</span>', current))
    bottom = f'<nav class="bottom-nav" aria-label="{tr("menu")}">{"".join(tabs)}</nav>'
    main = body if body_has_main else f'<main class="public-content">{body}</main>'
    return f'{header}{main}{bottom}<footer><span>{tr("footer")}</span><span> · {footer_links}</span></footer>'

def rarity_badge(rarity, lang):
    kinds = ['common','uncommon','rare','epic','legendary','hidden']
    if rarity not in kinds:
        return ''
    return f'<span class="rarity rarity-{rarity}">{RARITIES[lang][kinds.index(rarity)]}</span>'
