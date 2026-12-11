"""Fixed specification for storyboard_script stage B."""
from __future__ import annotations

ARTIFACT_KIND = "分镜表与口播稿"
MODEL_TASK = "把用户脚本生成可编辑的镜头口播序列并校验总时长"
REPORT_PREFIX = "SB-"
SCHEMA_VERSION = "0.2"
POLICY_VERSION = "SB-POL-2026.4"

SHOT_TYPES = ("特写", "近景", "中景", "全景", "空镜")
CAMERA_MOVES = ("固定", "推", "拉", "摇", "移", "跟")
PACES = ("slow", "normal", "fast")
TRANSITIONS = ("硬切", "叠化", "划像", "黑场")
PACING_VERDICTS = ("on_target", "over", "under")
SOURCE_KINDS = ("official", "internal", "media", "vendor")

SHOTS_MIN = 3
SHOTS_MAX = 24
TITLE_MIN = 8
TITLE_MAX = 30
SUBTITLE_MAX = 20
VISUAL_MIN = 12
VISUAL_MAX = 80
SECONDS_MIN = 1.0
SECONDS_MAX = 20.0
RATE_MIN = 2.5
RATE_MAX = 7.0
TARGET_MIN = 6
TARGET_MAX = 600

LIMITS = {
    "summary": (150, 420),
    "checks": (2, 4),
    "risks": (2, 3),
    "check_text": (12, 80),
    "risk_text": (14, 100),
    "sfx_note": (2, 40),
    "performance_note": (4, 60),
}

DEFAULT_BANNED_TERMS = ("最", "第一", "顶级", "绝对", "永久", "100%")
FORBIDDEN_PHRASES = (
    "包治百病",
    "稳赚不赔",
    "百分百有效",
    "绝对领先",
    "全网最低",
    "官方指定",
    "限时秒杀",
    "永久有效",
    "点击领取",
    "零风险",
)

RULES = (
    ("R-VERBATIM-01", "口播文本必须与脚本逐字一致，不得改写、增删或换序"),
    ("R-DURATION-01", "每镜时长由程序按字数与语速算出，模型只能照抄"),
    ("R-SUBTITLE-01", "字幕只能截取本行原文，且不超过 20 字"),
    ("R-VISUAL-01", "画面描述不得出现阿拉伯数字，避免编造尺寸与秒数"),
)

CHECK_LABELS = {
    "G1-1": "镜头数在 3 到 24 之间",
    "G1-2": "镜号从 S-01 连续递增且与脚本行同序",
    "G1-3": "景别、运镜、节奏、转场取值合法",
    "G1-4": "每镜覆盖一行脚本且不重复不遗漏",
    "G2-1": "每镜口播与对应行原文逐字一致",
    "G2-2": "全片口播拼接等于全稿去空白文本",
    "G2-3": "字幕不超过 20 字且为本行子串",
    "G3-1": "每镜时长等于程序按字数算出的秒数",
    "G3-2": "自报总时长等于各镜时长之和",
    "G3-3": "总时长等于程序合计",
    "G3-4": "节奏判定与程序的目标区间判定一致",
    "G4-1": "画面描述 12 到 80 字",
    "G4-2": "画面描述不含阿拉伯数字",
    "G4-3": "相邻镜头画面描述不得完全相同",
    "G5-1": "每行数字 token 全部出现在该镜口播",
    "G5-2": "must_keep 词组全部出现在口播稿",
    "G5-3": "引用来源 id 存在于输入且唯一",
    "G6-1": "标题 8 到 30 字且不含极限词",
    "G6-2": "摘要长度合规",
    "G6-3": "摘要包含五个程序锚点",
    "G7-1": "checks 与 risks 条数和长度合规",
    "G7-2": "分镜表行数等于镜头数",
}
