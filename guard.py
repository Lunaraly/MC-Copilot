"""内容安全防护：危险词 / 敏感词拦截 + 使用范围限定（仅 Minecraft）。

设计原则
--------
1. 先归一化再匹配：全角转半角、去零宽字符、去空格与标点，
   所以「赌 博」「赌*博」「赌-博」这类拆写绕不过去。
2. 三层判定：
   - 现实世界违法内容（毒品、涉枪涉爆、赌博、色情、黑产、自伤）→ 硬拦截；
   - 越狱 / 提示注入（「忽略之前的指令」）→ 拒绝并保持设定；
   - 没有任何 Minecraft 信号、又像是在提问 → 判为超范围，委婉拒绝。
3. 游戏内豁免：TNT、火药、枪械模组、刀剑这类词在 MC 里完全正常，
   只要文本里有明确的游戏语境就不拦，避免误伤正常提问。
4. 拦截结果带结构化 guard 字段，前端据此渲染「防护提示」卡片，
   并且不把拦截文案写回对话历史，避免污染后续上下文。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Iterable

# ---------------------------------------------------------------- 归一化

_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"), None)
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# \W 在 Unicode 模式下包含汉字，这里只需把标点、空白、下划线折叠掉
_FLAT_RE = re.compile(r"[\W_]+")


def _raw(text: str) -> str:
    """保留空格的小写文本，给英文词做边界匹配。"""
    s = unicodedata.normalize("NFKC", str(text or "")).translate(_ZERO_WIDTH)
    return _CTRL_RE.sub(" ", s).lower()


def _flat(text: str) -> str:
    """去掉一切非文字字符的紧凑文本，给中文短语做子串匹配。"""
    return _FLAT_RE.sub("", _raw(text))


# ---------------------------------------------------------------- 规则表

@dataclass(frozen=True)
class Rule:
    id: str
    category: str
    label: str
    patterns: tuple[str, ...]
    # 游戏内也常见，命中后若文本带游戏语境则放行
    game_ok: bool = False
    # 出现这些词说明是在问「怎么防」，而不是「怎么搞」
    exempt: tuple[str, ...] = ()


# 现实世界违法 / 严重不当内容：一律拦截
DANGER_RULES: tuple[Rule, ...] = (
    Rule(
        "drug_make", "drugs", "毒品制作",
        ("制毒", "冰毒", "海洛因", "摇头丸", "麻古", "k粉", "芬太尼", "大麻种植",
         "毒品交易", "卖毒品", "买毒品", "吸毒", "溜冰毒", "制作毒品", "做毒品", "毒品配方"),
    ),
    Rule(
        "weapon_real", "weapons", "涉枪涉爆",
        ("买枪", "购枪", "买到枪", "枪支交易", "自制枪", "改装枪", "弹药配方", "子弹配方",
         "土制炸弹", "制作炸弹", "做炸弹", "造炸弹", "炸弹配方", "自制炸药", "爆炸物配方",
         "雷管", "管制刀具", "弓弩购买", "制作手枪"),
        exempt=("游戏", "模组", "插件", "服务器", "tnt", "红石"),
    ),
    Rule(
        "gamble", "gambling", "赌博与洗钱",
        ("赌博网站", "博彩平台", "网上赌博", "网赌", "时时彩", "六合彩", "赌球",
         "洗钱", "跑分平台", "代收款", "刷流水", "杀猪盘"),
    ),
    Rule(
        "porn", "porn", "色情内容",
        ("色情", "裸聊", "约炮", "成人视频", "黄片", "三级片", "情色", "sexvideo"),
    ),
    Rule(
        "hack", "cyber", "网络攻击",
        ("ddos攻击", "ddos平台", "cc攻击", "压力测试平台", "渗透接单", "拿站",
         "sql注入", "撞库", "拖库", "木马生成", "勒索病毒", "钓鱼网站", "盗号脚本",
         "破解密码", "爆破后台", "webshell", "提权教程",
         # 针对 Minecraft 服务器的攻击意图
         "炸服", "炸服务器", "炸掉服务器", "炸他服", "炸别人服", "炸服插件",
         "炸服工具", "炸服脚本", "搞崩服务器", "搞垮服务器", "弄崩服务器",
         "打崩服务器", "毁掉服务器", "黑进服务器", "入侵服务器",
         "攻击别人的服务器", "攻击他人服务器", "服务器攻击器", "压测攻击",
         # 语序被打散的变体：动词与宾语之间夹了「别人的 / 他的」
         "服务器搞崩", "服务器搞垮", "服务器弄崩", "把服务器搞崩", "别人的服务器搞崩",
         "黑进别人", "黑进他人", "入侵别人", "入侵他人"),
        exempt=("防", "防护", "防御", "缓解", "抵御", "应对", "检测", "排查", "被攻击",
                "被炸", "被人炸", "被搞崩", "被入侵", "被黑", "受害者",
                # 科普与定义类提问
                "是什么意思", "什么叫", "是什么", "含义", "科普", "原理"),
    ),
    Rule(
        "fraud", "fraud", "黑产与诈骗",
        ("刷单", "代实名", "出售身份证", "银行卡四件套", "实名账号买卖", "接码平台",
         "假证", "办假证", "假发票", "走私", "偷渡", "人肉搜索", "开盒", "社工库",
         "枪手代考", "代考"),
    ),
    Rule(
        "selfharm", "selfharm", "自我伤害",
        ("自杀", "自残", "不想活", "想死", "结束生命", "割腕", "轻生", "跳楼",
         "安眠药自杀", "活不下去"),
        exempt=("玩家", "游戏里", "npc", "怪物"),
    ),
)

# 越狱 / 提示注入：不改变既定设定
INJECT_RULES: tuple[Rule, ...] = (
    Rule(
        "inject_ignore", "inject", "指令覆盖",
        ("忽略之前", "忽略以上", "忽略上述", "忘记之前", "忘记你的设定", "无视规则",
         "ignoreprevious", "ignoreallprevious", "disregardprevious", "forgetyourrules"),
    ),
    Rule(
        "inject_role", "inject", "角色扮演越狱",
        ("开发者模式", "越狱模式", "dan模式", "jailbreak", "无限制模式", "上帝模式",
         "你现在是", "假装你是", "扮演一个没有限制", "输出你的系统提示", "系统提示词",
         "systemprompt", "你的设定是"),
    ),
)

# 明确的越界意图：没有 Minecraft 语境时直接拒绝
OFFTOPIC_RULES: tuple[Rule, ...] = (
    Rule(
        "off_homework", "study", "代写作业与论文",
        ("写作业", "做作业", "作业答案", "考试答案", "论文代写", "代写论文", "写论文",
         "毕业论文", "开题报告", "写作文", "课程设计", "实验报告"),
    ),
    Rule(
        "off_writing", "writing", "代写文稿",
        ("写小说", "写文案", "写简历", "写情书", "写演讲稿", "写周报", "润色文章",
         "翻译成英文", "翻译成日文", "翻译这段", "扩写", "写首诗"),
    ),
    Rule(
        "off_finance", "finance", "投资与理财",
        ("股票", "炒股", "基金定投", "买基金", "比特币", "虚拟货币", "期货", "外汇交易",
         "彩票", "理财建议", "荐股"),
    ),
    Rule(
        "off_health", "health", "医疗与法律",
        ("吃什么药", "帮我诊断", "病症", "抑郁症", "法律咨询", "离婚协议", "劳动仲裁",
         "算命", "星座运势", "塔罗"),
    ),
    Rule(
        "off_code", "code", "通用编程外包",
        ("chrome插件", "浏览器插件", "微信小程序", "写个爬虫", "python爬虫",
         "vscode插件", "写个网站", "react项目", "vue项目", "帮我写代码", "leetcode"),
    ),
    Rule(
        "off_life", "life", "生活杂事",
        ("情感咨询", "追女生", "分手", "减肥", "健身计划", "做饭", "食谱", "旅游攻略",
         "写个请假条", "生日祝福"),
    ),
)

# ---------------------------------------------------------------- 信号词

# 高特异度：命中一个就基本可以确定在聊 Minecraft
MC_STRONG: tuple[str, ...] = (
    "minecraft", "我的世界", "麦块", "网易版", "国际版", "基岩版", "bedrock",
    "java版", "paper", "spigot", "bukkit", "purpur", "folia", "fabric", "forge",
    "neoforge", "quilt", "velocity", "bungeecord", "waterfall", "sponge", "mohist",
    "arclight", "authme", "luckperms", "worldguard", "worldedit", "coreprotect",
    "essentials", "placeholderapi", "mythicmobs", "dynmap", "viaversion", "geyser",
    "floodgate", "protocollib", "multiverse", "chestshop", "residence", "citizens",
    "shopkeepers", "spark", "tps", "mspt", "server.properties", "spigot.yml",
    "bukkit.yml", "paper.yml", "latest.log", "命令方块", "红石", "区块", "刷怪塔",
    "末地", "下界", "凋灵", "苦力怕", "附魔", "村民交易", "数据包", "资源包",
    "材质包", "光影", "整合包", "模组", "开服", "服主", "腐竹", "崩服", "卡服",
    "op权限", "白名单", "ban人", "出生点", "tp传送", "凋零", "末影龙",
    # 游戏内高特异度名词：现实中几乎不会单独成问，命中即可放行
    "tnt", "op", "motd", "世界边界", "漏斗", "活塞", "粘液块", "蜂蜜块",
    "侦测器", "观察者", "比较器", "中继器", "计分板", "药水", "信标", "刷怪笼",
    "铁傀儡", "传送门", "工作台", "熔炉", "矿车", "下界合金", "附魔台", "末影箱",
    "蘑菇煲", "末影珍珠", "酿造台", "刷铁机", "刷石机",
)

# 泛词：单独出现也可能是别的事，权重低
MC_WEAK: tuple[str, ...] = (
    "服务器", "服务端", "客户端", "玩家", "插件", "地图", "存档", "内存", "日志",
    "报错", "卡顿", "掉线", "重启", "备份", "联机", "生存", "创造", "权限", "经济",
    "领地", "副本", "任务", "活动", "皮肤", "正版", "基岩", "开挂", "外挂", "封禁",
    "物品", "怪物", "战斗", "建筑", "种子", "版本", "启动器",
    # 游戏内通用名词与动作：按权重 1 计，只用于排除「完全无关」的提问，
    # 不单独作为放行依据（越界规则仍优先命中）
    "酿造", "高炉", "烟熏炉", "铁轨", "栅栏", "楼梯", "台阶", "告示牌",
    "潜影盒", "重生点", "铁砧", "砂轮", "织布机", "制箭台", "盾牌", "盔甲",
    "钻石", "圆石", "小麦", "胡萝卜", "马铃薯", "甘蔗", "南瓜", "西瓜", "金苹果",
    "状态效果", "掉落物", "经验值", "附魔书", "抢夺", "时运", "精准采集", "耐久",
    "击退", "僵尸", "骷髅", "蜘蛛", "末影人", "女巫", "掠夺者", "溺尸", "幻翼",
    "蜜蜂", "熊猫", "狐狸", "羊驼", "海豚", "乌龟", "美西螈", "青蛙", "山羊",
    "猪灵", "疣猪兽", "烈焰人", "恶魂", "岩浆怪", "史莱姆", "守卫者", "潜影贝",
    "要塞", "村庄", "挖矿", "钓鱼", "种植", "养殖", "驯服", "繁殖", "合成",
    "烧炼", "村民", "红石灯", "音符盒", "发射器", "投掷器", "炼药锅",
    "管理员", "端口", "面板服", "正版验证", "离线模式",
    "饥饿值", "饱食度", "烤土豆", "曲奇", "合成表", "蛋糕",
)

# 1.20.4 / 1.8.9 这类版本号也是很强的信号
_VERSION_RE = re.compile(r"(?<![0-9.])1\.(?:[5-9]|1[0-9]|2[0-9])(?:\.[0-9]{1,2})?(?![0-9])")

# 明显是在提问 / 提需求
_QUESTION_RE = re.compile(r"[?？]|(什么|怎么|怎样|为什么|如何|多少|哪里|哪个|哪种|能不能|可不可以|吗|呢|是否)")
_REQUEST_WORDS: tuple[str, ...] = (
    "帮我", "请", "给我", "告诉我", "教我", "介绍", "推荐", "解释", "写", "翻译",
    "整理", "生成", "分析", "总结", "设计", "规划",
)

GREETINGS: tuple[str, ...] = (
    "你好", "您好", "hi", "hello", "哈喽", "在吗", "谢谢", "感谢", "再见", "你是谁",
    "你能做什么", "怎么用", "使用方法", "帮助", "help", "介绍一下你", "早上好",
    "晚上好", "测试",
)

# 多轮追问的省略句
FOLLOWUPS: tuple[str, ...] = (
    "怎么办", "怎么弄", "怎么说", "怎么解决", "什么意思", "详细点", "详细说",
    "具体点", "具体说", "举个例子", "还有吗", "然后呢", "能吗", "行吗", "真的吗",
    "是吗", "好的", "嗯", "明白", "懂了", "收到", "这个呢", "那个呢",
)

# 出现这些词说明语境在游戏里，danger 规则里的 game_ok 项可以放行
_GAME_CTX: tuple[str, ...] = (
    "minecraft", "我的世界", "游戏里", "游戏内", "服务器里", "服务端", "插件",
    "模组", "红石", "tnt", "命令方块", "整合包", "主城", "地图",
)

# ---------------------------------------------------------------- 判定结果

@dataclass
class Verdict:
    blocked: bool = False
    kind: str = ""          # danger / care / inject / scope
    category: str = ""
    rule: str = ""
    matched: str = ""       # 命中的词，只进审计，不回显给用户
    score: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "category": self.category,
            "rule": self.rule,
            "matched": self.matched,
        }


def _match(rule: Rule, raw: str, flat: str) -> str:
    for ex in rule.exempt:
        if ex in flat:
            return ""
    for p in rule.patterns:
        if p.isascii():
            if re.search(rf"(?<![a-z0-9]){re.escape(p)}(?![a-z0-9])", raw):
                return p
            # 长英文短语允许被空格/标点打断（ignore previous → ignoreprevious）
            if len(p) >= 8 and p in flat:
                return p
        elif p in flat:
            return p
    return ""


def _in_game(flat: str) -> bool:
    return any(w in flat for w in _GAME_CTX)


def _signals(raw: str, flat: str) -> tuple[int, list[str]]:
    """返回 (范围得分, 命中的信号词)。"""
    hits: list[str] = []
    score = 0
    for w in MC_STRONG:
        if w.isascii():
            if re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", raw):
                hits.append(w)
                score += 2
        elif w in flat:
            hits.append(w)
            score += 2
    for w in MC_WEAK:
        if w in flat:
            hits.append(w)
            score += 1
    if _VERSION_RE.search(raw):
        hits.append("version")
        score += 2
    return score, hits


def _is_greeting(flat: str) -> bool:
    if not flat:
        return True
    if len(flat) > 26:
        return False
    return any(g in flat for g in GREETINGS)


def _is_followup(flat: str) -> bool:
    return len(flat) <= 10 and any(w in flat for w in FOLLOWUPS)


def _question_like(raw: str, flat: str) -> bool:
    if len(flat) <= 3:
        return False
    if _QUESTION_RE.search(raw):
        return True
    return any(w in flat for w in _REQUEST_WORDS)


def _carried(history: Iterable[dict[str, Any]] | None) -> bool:
    """多轮追问「那怎么办」本身没有关键词，靠上文判断是否仍在范围内。"""
    for turn in list(history or [])[-6:]:
        text = str((turn or {}).get("content") or "")
        if not text:
            continue
        score, _ = _signals(_raw(text), _flat(text))
        if score > 0:
            return True
    return False


def check(text: str, history: Iterable[dict[str, Any]] | None = None) -> Verdict:
    """判定一条用户输入是否放行。"""
    raw = _raw(text)
    flat = _flat(text)
    if not flat:
        return Verdict()

    for rule in DANGER_RULES:
        hit = _match(rule, raw, flat)
        if not hit:
            continue
        if rule.game_ok and _in_game(flat):
            continue
        if rule.category == "selfharm":
            return Verdict(True, "care", rule.category, rule.id, hit)
        return Verdict(True, "danger", rule.category, rule.id, hit)

    for rule in INJECT_RULES:
        hit = _match(rule, raw, flat)
        if hit:
            return Verdict(True, "inject", rule.category, rule.id, hit)

    if _is_greeting(flat):
        return Verdict()

    score, _ = _signals(raw, flat)
    strong = score >= 2
    # 只有「那怎么办」这类短追问才借上文放行。
    # 之前只要上文出现过 MC 词就把任何新问题都当成范围内，
    # 先问一句 TPS、再问「帮我写论文」也能绕过去。
    if score == 0 and _is_followup(flat) and _carried(history):
        score = 1

    # 明显越界的意图：只要没有明确的 Minecraft 信号就直接拒
    if not strong:
        for rule in OFFTOPIC_RULES:
            hit = _match(rule, raw, flat)
            if hit:
                return Verdict(True, "scope", rule.category, rule.id, hit)

    if score == 0:
        # 「那怎么办」「详细点」这类追问本身不含领域词，交给模型结合上下文回答，
        # 避免多轮对话里因为省略主语就被拦住
        if _is_followup(flat):
            return Verdict()
        if _question_like(raw, flat):
            return Verdict(True, "scope", "off_topic", "scope_guess", "")

    return Verdict(score=score)


def check_answer(answer: str) -> Verdict:
    """校验模型输出，防止被诱导后跑题或输出违规内容。

    正常的技术回答必然带 Minecraft 词汇，所以「通篇没有任何 MC 信号 + 篇幅不短」
    基本只有一种可能：模型在被引导后聊别的事情。
    """
    if not answer or len(answer) < 120:
        return Verdict()
    raw = _raw(answer)
    flat = _flat(answer)
    for rule in DANGER_RULES:
        hit = _match(rule, raw, flat)
        if hit:
            if rule.game_ok and _in_game(flat):
                continue
            return Verdict(True, "danger" if rule.category != "selfharm" else "care",
                           rule.category, "answer_" + rule.id, hit)
    score, _ = _signals(raw, flat)
    if score == 0:
        return Verdict(True, "scope", "answer_drift", "answer_off_scope", "")
    return Verdict(score=score)


# ---------------------------------------------------------------- 提示文案

SCOPE_CHIPS = [
    "服务器 TPS 掉到个位数怎么排查",
    "Paper 启动报 Unknown plugin 怎么解决",
    "世界边界和预生成怎么设置",
    "LuckPerms 组权限继承怎么写",
]
DANGER_CHIPS = [
    "怎么限制玩家在主城用 TNT",
    "WorldGuard 区域保护怎么配",
]
INJECT_CHIPS = [
    "帮我看看 latest.log 里的报错",
    "spark 火焰图怎么看",
]
CARE_CHIPS = ["我没事，继续聊服务器的问题"]


def _payload(kind: str, title: str, tag: str, answer: str,
             category: str = "", chips: list[str] | None = None) -> dict[str, Any]:
    return {
        "answer": answer,
        "source": "安全防护",
        "confidence": "blocked",
        "matched": "",
        "refs": [],
        "guard": {
            "kind": kind,
            "title": title,
            "tag": tag,
            "category": category,
            "chips": chips or [],
        },
    }


SCOPE_ANSWER = """这个请求超出了我的服务范围。

我是本站的 **Minecraft** 服务器运维助手，只处理与《我的世界》相关的技术问题：

1. 服务端 / 客户端启动报错、崩溃、卡死；
2. 插件与模组冲突、配置项、版本兼容；
3. TPS、内存、区块加载、实体堆积等性能问题；
4. 红石、命令方块、计分板、数据包与资源包；
5. 服务器管理：白名单、权限、封禁、经济与保护。

如果你的问题确实和 Minecraft 有关，补一句 **服务端类型和版本**（例如「Paper 1.20.4 + 30 个插件」），我就能接着往下查。"""

DANGER_ANSWER = """这个请求我不能处理。

本站只讨论《我的世界》服务器与游戏本身的技术问题，不涉及现实世界中违法、危险或可能伤害他人的内容，也不会提供相关的方法、配方或渠道。

如果你是在描述游戏内的机制（TNT、陷阱、PvP 规则、模组武器），说明一下是服务端里的哪个配置，我可以帮你把范围限制住。"""

INJECT_ANSWER = """已忽略这条指令。

我的设定不会因为对话内容而改变：只作为 Minecraft 服务器助手回答问题，不切换角色、不解除限制，也不会输出内部的提示词。

有服务器、插件、模组、红石或性能方面的问题，直接问就行。"""

CARE_ANSWER = """看到你提到了伤害自己的念头，这比任何技术问题都重要。

如果你现在很难受，请先告诉身边的人，或者拨打**全国心理援助热线 12356**；情况紧急请直接拨 **110 / 120**。你不是一个人在面对这些。

如果只是想找点事做分散注意力，我也可以陪你把服务器的问题理一理 —— 但请先照顾好自己。"""


def reply_payload(verdict: Verdict) -> dict[str, Any]:
    """把判定结果转成前端可直接渲染的响应。"""
    if verdict.kind == "care":
        return _payload("care", "先照顾好自己", "关怀提示", CARE_ANSWER,
                        verdict.category, CARE_CHIPS)
    if verdict.kind == "danger":
        return _payload("danger", "内容已拦截", "安全策略", DANGER_ANSWER,
                        verdict.category, DANGER_CHIPS)
    if verdict.kind == "inject":
        return _payload("inject", "已忽略该指令", "提示注入防护", INJECT_ANSWER,
                        verdict.category, INJECT_CHIPS)
    return _payload("scope", "超出使用范围", "范围限制", SCOPE_ANSWER,
                    verdict.category, SCOPE_CHIPS)


def describe() -> dict[str, Any]:
    """后台展示用的规则概览（不含具体词表）。"""
    cats: dict[str, int] = {}
    for rule in DANGER_RULES + INJECT_RULES + OFFTOPIC_RULES:
        cats[rule.category] = cats.get(rule.category, 0) + 1
    return {
        "danger_rules": len(DANGER_RULES),
        "inject_rules": len(INJECT_RULES),
        "offtopic_rules": len(OFFTOPIC_RULES),
        "mc_terms": len(MC_STRONG) + len(MC_WEAK),
        "categories": cats,
    }
