"""Full localized policies shared by SSR and the React public-article view."""
import html
import json
from pathlib import Path

from app.web_seo import CONTACT_EMAIL, LABELS, REFUND_LABELS

PAGES = json.loads((Path(__file__).resolve().parents[1] / 'data' / 'legal_pages.json').read_text(encoding='utf-8'))['pages']
# Compatibility for policy consumers; all languages are explicit, never fallback.
PRIVACY = {lang: [(s['heading'], '\n\n'.join(s['paragraphs'])) for s in page['sections']] for lang, page in PAGES['privacy'].items()}
TERMS = {lang: [(s['heading'], '\n\n'.join(s['paragraphs'])) for s in page['sections']] for lang, page in PAGES['terms'].items()}


REFUND = {'zh': [('周期末取消', '可通过个人页的账单门户取消续费；无法访问时请联系我们。取消后不会再续费，Pro 权益保留至当前已付周期结束。'), ('账单错误退款', '如出现重复收费或其他账单错误，我们将在核实后对错误收费全额退款。本政策不限制适用法律赋予你的消费者权利。'), ('申请退款', '请发送邮件至 maximeshe@163.com，提供账号邮箱、付款或订单编号及问题说明；请勿发送完整银行卡号或密码。我们将在 3 个工作日内回复。'), ('退款到账时间', '批准的退款将通过支付服务商退回原付款方式。到账通常需要 5–10 个工作日，具体取决于支付服务商和发卡银行，可能更久；超过该时间仍未到账，请联系我们协助查询。')], 'en': [('Cancellation at period end', 'Cancel renewal through the billing portal on your profile, or contact us if you cannot access it. Cancellation stops future renewals; Pro access remains until the end of the current paid period.'), ('Billing error refunds', 'We provide a full refund of erroneous charges, including duplicate charges, after verification. This policy does not limit your consumer rights under applicable law.'), ('Request a refund', 'Email maximeshe@163.com with your account email, payment or order reference, and a description of the issue. Do not send full card details or passwords. We will reply within 3 business days.'), ('Refund timing', 'Approved refunds are returned to the original payment method through the payment provider. They typically take 5–10 business days to appear, depending on the payment provider and issuing bank, and may take longer. Contact us for help if the refund has not arrived after that time.')]}

def legal_body(kind, lang):
    if kind == 'refund':
        content_lang = 'zh' if lang == 'zh' else 'en'
        title = REFUND_LABELS.get(lang, REFUND_LABELS['en'])
        body = f'<article class="legal" lang="{content_lang}"><h1>{html.escape(title)}</h1>'
        for heading, text in REFUND[content_lang]:
            body += f'<section><h2>{html.escape(heading)}</h2><p>{html.escape(text)}</p></section>'
        return body + f'<p><a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a></p></article>'
    page = PAGES[kind][lang]
    e = html.escape
    title = LABELS[lang][5 if kind == 'privacy' else 6]
    body = f'<article class="legal" lang="{e(lang)}"><h1>{e(title)}</h1><p>{e(page["updated"])}</p>'
    body += '<nav class="legal-toc">' + ''.join(
        f'<a href="#legal-{e(s["id"], quote=True)}">{e(s["heading"])}</a>' for s in page['sections']
    ) + '</nav>'
    for section in page['sections']:
        body += f'<section><h2 id="legal-{e(section["id"], quote=True)}">{e(section["heading"])}</h2>'
        body += ''.join(f'<p>{e(text)}</p>' for text in section['paragraphs']) + '</section>'
    if kind == 'terms':
        body += f'<p><a href="/refund?lang={lang}">{html.escape(REFUND_LABELS.get(lang, REFUND_LABELS["en"]))}</a></p>'
    return body + f'<p><a href="mailto:{e(CONTACT_EMAIL, quote=True)}">{e(CONTACT_EMAIL)}</a></p></article>'
