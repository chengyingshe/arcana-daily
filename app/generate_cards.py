"""Generate the complete bilingual 78-card seed when data/cards.json is absent."""
import json
from pathlib import Path

MAJORS = [
("the-fool","The Fool","愚者"),("the-magician","The Magician","魔术师"),("the-high-priestess","The High Priestess","女祭司"),("the-empress","The Empress","皇后"),("the-emperor","The Emperor","皇帝"),("the-hierophant","The Hierophant","教皇"),("the-lovers","The Lovers","恋人"),("the-chariot","The Chariot","战车"),("strength","Strength","力量"),("the-hermit","The Hermit","隐者"),("wheel-of-fortune","Wheel of Fortune","命运之轮"),("justice","Justice","正义"),("the-hanged-man","The Hanged Man","倒吊人"),("death","Death","死神"),("temperance","Temperance","节制"),("the-devil","The Devil","恶魔"),("the-tower","The Tower","高塔"),("the-star","The Star","星星"),("the-moon","The Moon","月亮"),("the-sun","The Sun","太阳"),("judgement","Judgement","审判"),("the-world","The World","世界")]
SUITS = [("wands","Wands","权杖","inspiration and purposeful action","灵感与有方向的行动"),("cups","Cups","圣杯","emotion and connection","情感与联结"),("swords","Swords","宝剑","thought and honest discernment","思考与诚实辨别"),("pentacles","Pentacles","星币","resources and steady practice","资源与踏实实践")]
RANKS = [("ace","Ace","王牌"),("two","Two","二"),("three","Three","三"),("four","Four","四"),("five","Five","五"),("six","Six","六"),("seven","Seven","七"),("eight","Eight","八"),("nine","Nine","九"),("ten","Ten","十"),("page","Page","侍从"),("knight","Knight","骑士"),("queen","Queen","皇后"),("king","King","国王")]

def make():
    cards=[]
    for i,(slug,en,zh) in enumerate(MAJORS):
        cards.append(dict(slug=slug,name_en=en,name_zh=zh,arcana="major",suit=None,number=i,
          keywords_en=["awareness","choice","growth"],keywords_zh=["觉察","选择","成长"],
          upright_en=f"{en} invites you to notice the pattern shaping this moment and meet it with curiosity. It is a prompt to choose one grounded step rather than demand certainty.",
          upright_zh=f"{zh}邀请你留意此刻正在成形的模式，以好奇而非恐惧回应。它提示你不必追求确定答案，只需选择一个踏实的小行动。",
          reversed_en=f"{en} reversed can point to energy turned inward, delayed, or overextended. Pause and ask what needs gentler attention before moving on.",
          reversed_zh=f"{zh}逆位可能表示能量向内、延迟或用力过度。继续之前，不妨停下来看看什么需要更温和的关注。",
          reflection_en="What becomes possible if you respond with curiosity instead of certainty?",reflection_zh="如果用好奇代替确定，你会看见什么新的可能？",
          persona_en="warm, clear, and constructive",persona_zh="温和、清晰且有建设性",image_prompt_subject=f"symbolic scene inspired by {en}"))
    for suit,en_suit,zh_suit,theme_en,theme_zh in SUITS:
      for n,(rank,en_rank,zh_rank) in enumerate(RANKS,1):
        en=f"{en_rank} of {en_suit}"; zh=f"{zh_suit}{zh_rank}"; slug=f"{rank}-of-{suit}"
        cards.append(dict(slug=slug,name_en=en,name_zh=zh,arcana="minor",suit=suit,number=n,
          keywords_en=[theme_en.split()[0],"balance","practice"],keywords_zh=[theme_zh.split("与")[0],"平衡","实践"],
          upright_en=f"{en} brings attention to {theme_en}. Notice what is already working, then choose a small action that supports it without forcing an outcome.",
          upright_zh=f"{zh}把注意力带向{theme_zh}。先看见已经奏效的部分，再选择一个支持它的小行动，不必强求结果。",
          reversed_en=f"Reversed, {en} suggests that {theme_en} may be blocked or overused. A pause, a boundary, or a simpler next step may restore movement.",
          reversed_zh=f"逆位的{zh}提示{theme_zh}可能受阻或用力过度。暂停一下、设定边界或简化下一步，也许能恢复流动。",
          reflection_en=f"Where could a more balanced approach to {theme_en} help today?",reflection_zh=f"今天在哪件事上，以更平衡的方式面对{theme_zh}会有所帮助？",
          persona_en="grounded and encouraging",persona_zh="踏实而鼓励",image_prompt_subject=f"symbolic {en} scene"))
    return cards

def ensure(path: Path):
    if not path.exists(): path.write_text(json.dumps(make(),ensure_ascii=False,indent=2),encoding="utf-8")
if __name__=="__main__": ensure(Path(__file__).parents[1]/"data/cards.json")
