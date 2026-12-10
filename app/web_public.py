"""Public-only editorial pages. Never import account models or generated content."""
from datetime import date, datetime, timedelta, timezone
import hashlib
import html
import json
from pathlib import Path

from app.services.draw_engine import (RARITY_PROBABILITIES, PRO_RARITY_PROBABILITIES, DISCOVERED_RARITY_PROBABILITIES,
                                     genesis_probability, roll_foil, roll_rarity, DrawContext, PityState)
from app.web_seo import RARITIES
from app.web_odds import COPY as ODDS_COPY, odds_rules

ROOT = Path(__file__).resolve().parents[1]
CONTENT = ROOT / 'data/public_pages'
PUBLIC_PATHS = ('/tarot-meanings', '/daily-tarot', '/how-it-works', '/about', '/today', '/today/archive')
# Public calendar begins with this editorial release, not historical user activity.
ARCHIVE_START = date(2026, 12, 2)


def today():
    return datetime.now(timezone.utc).date()


def archive_dates():
    return [ARCHIVE_START + timedelta(days=n) for n in range(max(0, (today()-ARCHIVE_START).days+1))]


def copy(lang):
    return json.loads((CONTENT / f'{lang}.json').read_text())


def public_copy(path, lang):
    data = copy(lang)
    if path == '/odds':
        index = 7
    elif path in PUBLIC_PATHS:
        index = PUBLIC_PATHS.index(path)
    elif path.startswith('/today/'):
        try:
            day = date.fromisoformat(path[7:])
        except ValueError:
            return None
        if path != '/today/'+day.isoformat() or not ARCHIVE_START <= day <= today():
            return None
        index = 4
    else:
        return None
    title = data['titles'][index]
    if path.startswith('/today/') and path != '/today/archive':
        title += ' — ' + path[7:]
    return {'title': title + ' | Arcana Daily', 'description': title + ' — ' + data['faq'][0]['answer']}


def table(headers, rows, css_class="table-scroll"):
    e = html.escape
    return f'<div class="{css_class}"><table><thead><tr>'+''.join('<th scope="col">'+e(str(x))+'</th>' for x in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+str(x)+'</td>' for x in row)+'</tr>' for row in rows)+'</tbody></table></div>'


def odds_body(lang):
    data = copy(lang); labels = data['labels']; e = html.escape
    names = ODDS_COPY[lang]
    total = sum(RARITY_PROBABILITIES.values())
    rows = [(e(label), f'{weight*100:g}%', f'{weight/total*100:.6f}%',
             f'{PRO_RARITY_PROBABILITIES[tier]*100:g}%')
            for (tier, weight), label in zip(RARITY_PROBABILITIES.items(), RARITIES[lang])]
    body = ('<h2>'+e(labels[6])+'</h2><p>'+e(names['planRules'])+'</p>'
            +table([labels[3], names['freeWeight'], names['freeChance'], names['proChance']], rows, 'table-scroll plan-odds'))
    weights = DISCOVERED_RARITY_PROBABILITIES
    total = sum(weights.values())
    rows = [(e(RARITIES[lang][list(RARITY_PROBABILITIES).index(k)]), f'{v*100:g}%', f'{v/total*100:.6f}%') for k,v in weights.items()]
    body += '<h2>'+e(labels[7])+'</h2>'+table(labels[3:6],rows)
    body += '<h2>'+e(labels[8])+'</h2>'+''.join('<p>'+e(p)+'</p>' for p in data['method'])
    rows = [(n, f'{genesis_probability(n)*100:.4f}%', f'{genesis_probability(n,is_pro=True)*100:.4f}%') for n in (0,1,10,20,40,60,100)]
    body += table([labels[9],labels[10],labels[11]], rows)
    # Derive thresholds from the actual predicate, without duplicating engine constants.
    class Probe:
        def __init__(self, value): self.value = value
        def random(self, step): return self.value
    def foil_rate(pro):
        lo,hi = 0.0,1.0
        for _ in range(52):
            mid=(lo+hi)/2
            if roll_foil(Probe(mid),is_pro=pro): lo=mid
            else: hi=mid
        return (lo+hi)/2*100
    body += table([labels[12],labels[10],labels[11]],[(labels[12],f'{foil_rate(False):.2f}%',f'{foil_rate(True):.2f}%')])
    thresholds=[]
    for tier in ('rare','epic'):
        values=[]
        for pro in (False,True):
            context=DrawContext('public-method','daily','2000-01-01',0,is_pro=pro)
            threshold=next(n for n in range(1000) if roll_rarity(Probe(0),PityState(**{'since_'+tier:n}),context)==tier)
            values.append(threshold)
        thresholds.append((RARITIES[lang][list(RARITY_PROBABILITIES).index(tier)],*values))
    body += table([labels[3]+' — '+labels[9],labels[10],labels[11]],thresholds)
    return body + odds_rules(lang)


def public_page(path, lang, cards):
    meta = public_copy(path, lang)
    if not meta: return None
    data = copy(lang); e = html.escape; labels = data['labels']
    body = '<h1>'+e(meta['title'].split(' | ')[0])+'</h1>'
    if path == '/odds':
        body += odds_body(lang)
    elif path == '/tarot-meanings':
        body += '<p>'+e(data['intro'][0])+'</p><p>'+e(data['intro'][4])+'</p>'
        groups = [('major',None),('minor','wands'),('minor','cups'),('minor','swords'),('minor','pentacles')]
        for arcana,suit in groups:
            subset=[c for c in cards if c['arcana']==arcana and (suit is None or c['suit']==suit)]
            if not subset: continue
            group_names={
                'zh':['大阿卡纳','权杖','圣杯','宝剑','星币'],
                'en':['Major arcana','Wands','Cups','Swords','Pentacles'],
                'ja':['大アルカナ','ワンド','カップ','ソード','ペンタクル'],
                'ko':['메이저 아르카나','완드','컵','소드','펜타클'],
                'es':['Arcanos mayores','Bastos','Copas','Espadas','Oros'],
                'fr':['Arcanes majeurs','Bâtons','Coupes','Épées','Deniers'],
                'de':['Große Arkana','Stäbe','Kelche','Schwerter','Münzen'],
            }
            body += '<h2>'+e(group_names[lang][groups.index((arcana,suit))])+'</h2>'
            # Card names and meanings are drawn from the same maintained deck.
            rows=[]
            for c in subset:
                name=c.get('name_'+lang) or c['name_en']
                rows.append((f'<a href="/cards/{e(c["slug"])}?lang={lang}">{e(name)}</a>',e(c.get('upright_'+lang) or c['upright_en']),e(c.get('reversed_'+lang) or c['reversed_en'])))
            body += table(labels[:3],rows)
    elif path in ('/daily-tarot','/how-it-works','/about'):
        body += '<p>'+e(data['intro'][PUBLIC_PATHS.index(path)])+'</p>'
    elif path == '/today/archive':
        body += '<ul>'+''.join(f'<li><a href="/today/{d}?lang={lang}">{d}</a></li>' for d in reversed(archive_dates()))+'</ul>'
    else:
        day=today() if path=='/today' else date.fromisoformat(path[7:])
        ordered=sorted(cards,key=lambda c:c['slug'])
        c=ordered[int.from_bytes(hashlib.sha256(('public-calendar-v1:'+str(day)).encode()).digest()[:8],'big')%len(ordered)]
        name=c.get('name_'+lang) or c['name_en']
        body += '<p>'+e(data['faq'][1]['answer'])+'</p>'+f'<time datetime="{day}">{day} UTC</time><h2><a href="/cards/{e(c["slug"])}?lang={lang}">{e(name)}</a></h2>'
        for key,label in (('upright',labels[1]),('reversed',labels[2])):
            body += '<h3>'+e(label)+'</h3><p>'+e(c.get(key+'_'+lang) or c[key+'_en'])+'</p>'
        body += f'<a href="/today/archive?lang={lang}">{e(data["titles"][5])}</a>'
    faq = data['faq'] if path != '/odds' else []
    if faq:
        body += '<section class="public-faq"><h2>'+e(data['titles'][6])+'</h2>'+''.join('<h3>'+e(item['question'])+'</h3><p>'+e(item['answer'])+'</p>' for item in faq)+'</section>'
    body += '<nav>'+''.join(f'<a href="{p}?lang={lang}">{e(data["titles"][i])}</a> ' for i,p in enumerate(PUBLIC_PATHS))+'</nav>'
    return {**meta,'html':body,'faq':faq,'lang':lang}


_CARD_FAQ_COPY = {'zh': ('常见问题', '正位是什么意思？', '逆位是什么意思？', '这张牌如何帮助我反思感情？', '这张牌如何帮助我反思事业？', '这张牌如何帮助我反思金钱？'),
 'en': ('Frequently asked questions',
        'What does this card mean upright?',
        'What does this card mean reversed?',
        'How can this card inform reflection on relationships?',
        'How can this card inform reflection on work?',
        'How can this card inform reflection on money?'),
 'ja': ('よくある質問',
        '正位置では何を意味しますか？',
        '逆位置では何を意味しますか？',
        '恋愛や人間関係についてどう振り返れますか？',
        '仕事についてどう振り返れますか？',
        'お金についてどう振り返れますか？'),
 'ko': ('자주 묻는 질문',
        '정방향은 어떤 의미인가요?',
        '역방향은 어떤 의미인가요?',
        '관계를 어떻게 돌아볼 수 있나요?',
        '일을 어떻게 돌아볼 수 있나요?',
        '돈에 대해 어떻게 돌아볼 수 있나요?'),
 'es': ('Preguntas frecuentes',
        '¿Qué significa esta carta al derecho?',
        '¿Qué significa esta carta invertida?',
        '¿Cómo ayuda a reflexionar sobre las relaciones?',
        '¿Cómo ayuda a reflexionar sobre el trabajo?',
        '¿Cómo ayuda a reflexionar sobre el dinero?'),
 'fr': ('Questions fréquentes',
        'Que signifie cette carte à l’endroit ?',
        'Que signifie cette carte à l’envers ?',
        'Comment aide-t-elle à réfléchir aux relations ?',
        'Comment aide-t-elle à réfléchir au travail ?',
        'Comment aide-t-elle à réfléchir à l’argent ?'),
 'de': ('Häufige Fragen',
        'Was bedeutet diese Karte aufrecht?',
        'Was bedeutet diese Karte umgekehrt?',
        'Wie hilft diese Karte, über Beziehungen nachzudenken?',
        'Wie hilft diese Karte, über die Arbeit nachzudenken?',
        'Wie hilft diese Karte, über Geld nachzudenken?')}


def card_article(slug, lang):
    # Only deck slugs may be passed by callers; still constrain filesystem access.
    import re
    if not re.fullmatch(r'[a-z0-9-]+',slug): return None
    file=ROOT/'data/card_articles'/f'{slug}.json'
    if not file.exists(): return None
    article=json.loads(file.read_text()).get('languages',{}).get(lang)
    if not article: return None
    e=html.escape
    sections=article.get('sections',{})
    body='<article class="card-longform">'
    for key,section in sections.items():
        body += '<section><h2>'+e(section['heading'])+'</h2>'
        paragraphs=section['body'].split('\n\n')
        body += ''.join('<p>'+e(p)+'</p>' for p in paragraphs if p.strip())+'</section>'
    heading, *questions = _CARD_FAQ_COPY[lang]
    faq = []
    for key, question in zip(('upright','reversed','love','career','money'), questions):
        answer = sections.get(key, {}).get('body', '').split('\n\n', 1)[0].strip()
        if answer:
            faq.append({'question':question,'answer':answer})
    if faq:
        body += '<section class="public-faq"><h2>'+e(heading)+'</h2>'
        body += ''.join('<h3>'+e(x['question'])+'</h3><p>'+e(x['answer'])+'</p>' for x in faq)+'</section>'
    return {'title':article.get('title',''),'html':body+'</article>','lang':lang,'sections':sections,'faq':faq}


def faq_schema(faq):
    return {'@context':'https://schema.org','@type':'FAQPage','mainEntity':[{'@type':'Question','name':x['question'],'acceptedAnswer':{'@type':'Answer','text':x['answer']}} for x in faq]}


def llms_text(cards, full=False):
    from app.web_seo import SITE_URL
    lines=['# Arcana Daily','> Tarot reference and entertainment for self-reflection, not prediction or professional advice.','Public pages do not expose private readings or generated personal cards.','Languages: zh, en, ja, ko, es, fr, de. Add ?lang=CODE to public links.','']
    for path in PUBLIC_PATHS+('/odds','/privacy','/terms','/cards'):
        lines.append(f'- {SITE_URL}{path}?lang=en')
    for c in cards:
        lines.append(f'\n## {c["name_en"]}\n{SITE_URL}/cards/{c["slug"]}?lang=en')
        if full:
            lines.extend([c['upright_en'],c['reversed_en']])
            article=card_article(c['slug'],'en')
            if article:
                for section in article['sections'].values():
                    lines.extend(['### '+section['heading'],section['body']])
    return '\n'.join(lines)+'\n'
