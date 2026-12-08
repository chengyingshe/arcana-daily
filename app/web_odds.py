"""Public odds rendered in the SPA shell, including when scripts are off."""
import html
import json
from pathlib import Path

from app.services.draw_engine import RARITIES as TIERS, RARITY_PROBABILITIES
from app.services.v28_service import STARDUST
from app.web_seo import RARITIES

COPY = json.loads(Path(__file__).with_name('odds_copy.json').read_text(encoding='utf-8'))
AUDIT = {
    'en': 'Each ledger entry records a SHA-256 fingerprint linked to the preceding entry. Open the verification link on a draw to check that fingerprint and, when available, its daily Merkle proof. This checks the recorded result, not independently sampled randomness.',
    'zh': '每笔账本记录通过 SHA-256 指纹连接上一笔记录。打开抽牌结果中的验证链接，可检查指纹以及可用的每日 Merkle 证明。这验证的是记录，并非独立验证随机性。',
    'ja': '各台帳記録は SHA-256 の指紋で前の記録とつながります。結果の検証リンクから指紋と、利用可能な場合は日次 Merkle 証明を確認できます。記録の検証であり、乱数の独立検証ではありません。',
    'ko': '각 원장 항목은 SHA-256 지문으로 앞 항목에 연결됩니다. 추첨 결과의 검증 링크에서 지문과, 제공되는 경우 일일 Merkle 증명을 확인할 수 있습니다. 이는 기록 검증이며 무작위성의 독립 검증은 아닙니다.',
    'es': 'Cada asiento enlaza con el anterior mediante una huella SHA-256. Usa el enlace del resultado para comprobar la huella y, si está disponible, su prueba diaria de Merkle. Esto verifica el registro, no el azar de forma independiente.',
    'fr': 'Chaque entrée est reliée à la précédente par une empreinte SHA-256. Le lien du tirage permet de vérifier cette empreinte et, si disponible, sa preuve de Merkle quotidienne. Cela vérifie le résultat inscrit, pas le hasard de manière indépendante.',
    'de': 'Jeder Eintrag ist über einen SHA-256-Fingerabdruck mit dem vorherigen verknüpft. Über den Link in der Ziehung lassen sich der Fingerabdruck und, falls verfügbar, der tägliche Merkle-Nachweis prüfen. Verifiziert wird der Eintrag, nicht unabhängig die Zufälligkeit.',
}


def odds_body(lang):
    copy = COPY[lang]
    e = html.escape
    t = lambda key: e(copy[key])
    pairs = list(zip(TIERS, RARITIES[lang]))
    cards = ''.join(f'<div><span class="rarity {tier}">{e(label)}</span><b>{RARITY_PROBABILITIES[tier] * 100:g}%</b></div>'
                    for tier, label in pairs)
    sections = ''.join(f'<section class="surface"><h2>{t(title)}</h2><p>{t(body)}</p></section>' for title, body in (
        ('pityRules', 'pityBody'), ('resonanceRules', 'resonanceBody'), ('hiddenRules', 'hiddenBody'), ('foilRules', 'foilBody'),
    ))
    dust = ''.join(f'<tr><th scope="row">{e(label)}</th><td>{STARDUST[tier]}</td></tr>' for tier, label in pairs)
    return (f'<main class="page odds"><p class="eyebrow">TRANSPARENT ODDS</p><h1>{t("oddsTitle")}</h1>'
            f'<p>{t("oddsIntro")}</p><p class="concepts">{t("concepts")}</p>'
            f'<section class="surface"><h2>{t("baseOdds")}</h2><div class="odds-grid">{cards}</div></section>{sections}'
            f'<section class="surface"><div class="table-wrap"><table><caption>{e(copy["stardust"].replace("{n}", "").strip(": ：·"))}</caption>{dust}</table></div></section>'
            f'<section class="surface"><h2>{t("verifyTitle")}</h2><p>{e(AUDIT[lang])}</p></section></main>')
