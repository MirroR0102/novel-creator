"""生成演示小说《雾港来信》，用于本地查看工作台 / 设定中心 / 审稿清单等界面。

用法：
    .venv\\Scripts\\python.exe scripts\\seed_demo_novel.py
    .venv\\Scripts\\python.exe scripts\\seed_demo_novel.py --data-dir data

默认在项目的 data 目录下创建（或重置）账号 demo（密码 demo12345）和小说《雾港来信》。
内容全部由脚本内置，不调用大模型，可以重复运行。
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sqlalchemy import select  # noqa: E402

from novel_assistant import workspace  # noqa: E402
from novel_assistant.chapter_history import atomic_write_text  # noqa: E402
from novel_assistant.chapters import save_chapter_content, save_chapter_settings  # noqa: E402
from novel_assistant.config import Settings  # noqa: E402
from novel_assistant.conversations import append_history, save_status  # noqa: E402
from novel_assistant.database import Base, ensure_schema, make_engine, make_session_factory  # noqa: E402
from novel_assistant.models import Novel, User  # noqa: E402
from novel_assistant.security import hash_password  # noqa: E402
from novel_assistant.storage import ensure_data_layout, ensure_user_dir  # noqa: E402
from novel_assistant.workspace import (  # noqa: E402
    append_changelog,
    bootstrap_novel,
    resolve_novel_path,
    write_shared_file,
)

TITLE = "雾港来信"
DEFAULT_USERNAME = "demo"
DEFAULT_PASSWORD = "demo12345"
UPDATED_AT = "2026-12-30 10:00:00"

OUTLINE = """# 大纲

《雾港来信》是一部悬疑向都市奇幻长篇，约 8 章、目标 12 万字。
主线：雾港邮局的年轻投递员沈雾在死信房发现一封收信人是失踪好友林晚、寄信人却是自己的无主信，
由此与港务局调查员陆沉舟一起追查十二年前的「望潮号」海难与三年前的「灯灭之夜」。

## 核心设定

- 雾港每年十月进入雾季。雾季的夜里，外海会传来不属于任何航船的钟声。
- 逆潮钟是旧钟楼的报时机关，指针逆行时，说明雾里的航道与白天不同。
- 无主信：寄给已故或失踪之人的信，按规矩封存在邮局死信房。

## 分卷与章节

### 第一卷 无主信

1. 无主来信：沈雾在死信房发现寄给林晚、寄信人是自己的信，火漆是逆潮钟。
2. 潮汐钟：沈雾找港务局调查员陆沉舟，二人夜探旧档案室，发现海难报告被篡改。
3. 灯塔日志：二人登上停用灯塔，找到林晚被撕去数页的守灯日志，遇见神秘少女苏白。
4. 茶叶罐里的信：周伯交出沈望留下的旧信，林晚失踪前的留言指向港务局与望潮号。

### 第二卷 望潮号

5. 停职调查员：陆沉舟的停职身份暴露，陈怀安施压，二人转入暗查。
6. 逆潮钟：旧钟楼在雾夜再次逆行，沈雾找到十二年前的乘船名单。
7. 雾中渡口：苏白带二人穿过雾中渡口，见到被困在雾里的林晚。
8. 灯亮之时：灯塔重新点亮，陈怀安被揭穿，沈雾完成与林晚的约定。

## 主题

记忆与选择：灯可以灭，但总有人愿意重新点亮它。
"""

WORLD = """# 世界观

## 雾港

雾港是一座建在旧河口上的海港城市，港口经济依赖海运与渔业。每年十月到次年一月是雾季，
来自外海的浓雾会在傍晚漫进城区，能见度不到十米。雾季期间，港务局会实施夜航管制。

## 雾季与潮汐

- 雾季的雾不是普通的海雾。老港人相信，雾里藏着另一条航道，只有听见钟声的人才能找到。
- 旧钟楼与灯塔是雾港的两处报时点。雾季夜里，若听到外海传来钟声，说明「逆潮」出现了。
- 逆潮时，船只会偏离正常航线。十二年前的望潮号就是在逆潮之夜失事。
- 灯塔的灯有三盏：主灯、副灯、应急灯。传说三盏全灭时，雾里会「吐出」不属于这个世界的船。

## 势力与机构

### 雾港邮局
负责全城信件投递与死信归档。死信房位于邮局最深处，保存几十年无法投递的信件，规矩极严。

### 港务局
管理港口航道、船舶登记与夜航许可。陈怀安任局长。十二年来一直以「安全」为由封锁望潮号相关档案。

### 雾港灯塔管理所
原本独立于港务局，三年前因经费不足被并入港务局。林晚是最后一位正式看守人。

## 重要地点

- 死信房：邮局最深处的档案间，按年份分格存放无主信。
- 旧码头：港务局所在地，尽头可以望见外海。
- 雾港灯塔：停用三年的白色灯塔，沈雾的父亲沈望曾在此任灯手。
- 旧钟楼：港务局后院，钟面可逆行，是逆潮的「报时器」。
- 雾中渡口：老渡口，雾季时会出现一班不在时刻表上的渡船。

## 历史

- 十二年前（望潮号海难）：望潮号在雾季夜航时触礁，官方记录船上七人全部失踪，实际船上有九人。
  遇难者包括灯塔灯手沈望。事后港务局修改了海难报告。
- 三年前（灯灭之夜）：雾季，灯塔主灯突然熄灭，看守人林晚失踪，官方宣告其死亡。
"""

CHARACTERS_DRAFT = """# 人物设定

## 沈雾（主角）

二十二岁，雾港邮局投递员，负责死信房。父亲沈望是十二年前望潮号海难的失踪者之一。
性格坚韧、好奇，嘴硬心软，习惯把事情记在随身的小本子上。
"""

CHARACTERS = """# 人物设定

## 沈雾（主角）

- 年龄：22 岁
- 身份：雾港邮局投递员，负责死信房
- 外貌：个子不高，常穿洗得发白的邮局制服，斜挎一只蓝线邮包
- 性格：坚韧、好奇、嘴硬心软
- 动机：查明好友林晚失踪的真相，也想弄明白父亲的过去
- 秘密：父亲沈望是十二年前望潮号海难的失踪者之一，她一直回避这件事
- 成长线：从逃避父亲失踪的真相，到主动追查雾港旧案

## 陆沉舟（调查员）

- 年龄：28 岁
- 身份：港务局调查员，半年前被停职，仍在暗中调查港务局旧案
- 外貌：白衬衫、袖口常卷到小臂，随身带一只旧皮包
- 性格：冷静、克制，做事讲证据
- 动机：查清望潮号海难被掩盖的真相
- 秘密：停职通知是陈怀安亲自签发的

## 林晚（灯塔看守人）

- 年龄：24 岁（三年前失踪时）
- 身份：雾港灯塔最后一位正式看守人，沈雾少年时的好友
- 性格：沉静、执拗，答应的事一定会做到
- 动机：守住灯塔的灯
- 现状：三年前「灯灭之夜」失踪，被官方宣告死亡
- 秘密：失踪前把一封信托付给周伯，并留下被撕去数页的守灯日志

## 陈怀安（港务局局长）

- 年龄：50 岁
- 身份：雾港港务局局长
- 性格：体面、儒雅，善于用规矩压人
- 动机：维持港口秩序，掩盖望潮号事故与旧档案
- 秘密：十二年前亲自下令封存望潮号记录，半年前签发陆沉舟的停职通知

## 周伯（死信房档案员）

- 年龄：63 岁
- 身份：雾港邮局死信房老档案员
- 性格：慢条斯理、爱喝茶，讲规矩但心软
- 动机：守住对老友沈望的承诺
- 秘密：替沈望藏了一只铁皮茶叶罐，里面是望潮号相关旧信

## 苏白（神秘少女）

- 年龄：17 岁
- 身份：雾中渡口摆渡人的养女，能听懂雾里的声音
- 性格：直接、古怪，不按常理出牌
- 动机：等灯塔重新亮起来，等林晚回来
- 秘密：林晚曾救过她，她一直把林晚当姐姐

## 人物关系

- 沈雾 — 林晚：少年挚友，约定一起守夜看灯
- 沈雾 — 陆沉舟：从互相戒备到搭档
- 沈雾 — 周伯：上下级，也是引路人
- 陆沉舟 — 陈怀安：上下级，暗中调查对象
- 周伯 — 沈望（已故）：旧同事与老友
- 苏白 — 林晚：被林晚救过的少女，视其为姐姐
"""

TOC = """# 章节目录

- 第1章 无主来信
- 第2章 潮汐钟
- 第3章 灯塔日志
- 第4章 茶叶罐里的信

第5章《停职调查员》已有章节卡，尚未开始写作。
"""

CHAPTER_1_DRAFT = """# 第1章 无主来信

雾港的雾季从十月开始。

沈雾把最后一摞退回的信塞进死信房时，墙上的铜钟正好敲了五下。邮局的窗玻璃蒙着一层水汽，外面的码头只剩下桅杆的轮廓，像一排插在雾里的黑色钉子。

“又是三封查无此人。”她朝里间喊了一声。

周伯端着搪瓷茶缸慢悠悠出来，老花镜滑到鼻尖：“搁左边第三格。按年份放，别乱。”

死信房是邮局最里面的小房间，木架从地板一直顶到天花板，塞满了几十年没能送出去的信。沈雾不喜欢这里，空气里总有一股旧纸和潮气混在一起的味道。可整个邮局只有她愿意接这份差事——三年前，她最好的朋友林晚在灯塔上失踪之后，她就觉得，信这种东西，总得有人替它们守着。

她拉开第三格抽屉，手指忽然停住了。

最上面压着一封没有邮戳的信。牛皮纸信封，边角被海水泡得发皱，正面写着两个字：林晚。

她的呼吸顿了一下。收信人：林晚，雾港灯塔看守人。寄信人那一栏，工工整整地写着——沈雾。

是她自己的字。可她不记得自己写过这封信。

更奇怪的是火漆。暗红色的封蜡上压着一枚小小的图案，不是邮局的章，而是一口钟——钟面里的指针逆着方向，正指向十二点。

“周伯，”她举起信封，“您见过这种火漆吗？”

周伯的茶缸停在半空。只停了一瞬，他就低下头，吹了吹浮在水面的茶叶：“死信房里什么怪东西没有。放回去，写个登记，明天送去档案室。”

“可这封信是寄给我的。”

“寄给林晚的。”周伯纠正她，声音比刚才低了一些，“林晚已经不在了。”

窗外，雾里传来一声悠长的汽笛。沈雾把信封翻过来，在封口的背面，她看见一行几乎被水洇掉的小字：

“别让灯灭第三次。”

她的后背忽然有些发凉。灯塔的灯，三年前灭过一次。可在雾港，只有很少的人知道，那并不是第一次。
"""

CHAPTER_1 = CHAPTER_1_DRAFT.replace(
    "像一排插在雾里的黑色钉子",
    "像一排泡在奶白雾气里的旧木桩",
)

CHAPTER_2 = """# 第2章 潮汐钟

第二天一早，沈雾带着那封无主信去了港务局。

港务局在旧码头尽头，一栋灰色的三层小楼，门口挂着“雾港航道管理处”的铜牌。接待她的调查员叫陆沉舟，白衬衫袖口卷到小臂，桌上摊着一叠发黄的航运记录。

“你是说，一封寄给死者的信，寄信人是你自己？”他连头都没抬。

“我没开玩笑。”

陆沉舟这才看了她一眼。他伸出手：“信给我看看。”

他的指腹停在信封的火漆上，眉头慢慢皱起来：“逆潮钟。”

“你认识？”

“十二年前，‘望潮号’失事的那天晚上，港务局的旧钟楼也停过一回。钟面上的指针就是倒着走的。”他拉开抽屉，取出一张旧剪报，上面印着当年海难的新闻：望潮号在雾季夜航时触礁，船上九人全部失踪，其中包括灯塔灯手沈望。

沈雾盯着“沈望”两个字，手指不自觉地收紧。那是她父亲。

“官方记录说，那晚的雾太大，灯塔的灯又坏了。”陆沉舟把剪报推到她面前，“可我看过旧档案室的维修日志，那盏灯在出事前三天刚刚检修过。”

“所以你也在查这件事？”

陆沉舟没有回答。他起身锁上办公室的门，压低声音：“十二年前，望潮号运的不是普通货物。港务局说它沉在雾里，可每年的雾季，都有人听见钟声从外海传回来。”

那天下午，他们一起去了港务局的旧档案室。走廊尽头的铁门落满灰尘，门锁却是新的。陆沉舟从口袋里摸出一把钥匙，试了两次才拧开。

“你怎么会有这里的钥匙？”

“档案室归港务局管，我归港务局管。”他说得很平静。

档案室里，十二年前的《海难调查报告》只剩下薄薄几页。沈雾翻到最后一页，发现日期被人用刀片刮掉了，只剩下一点残留的墨迹。

窗外，雾正一点点漫上来。陆沉舟把报告塞进包里，忽然问：“你那个邮包里，装的到底是什么？”

沈雾低头看了一眼自己斜挎的蓝线邮包。那是父亲留下的唯一一件东西，包带内侧缝着一块早已褪色的小布标。

“我也不知道。”她说，“但周伯一定知道些什么。”
"""

CHAPTER_3 = """# 第3章 灯塔日志

雾季的夜晚来得很快。傍晚六点，雾港的街灯就一盏盏亮了，光晕在雾里散成一团团模糊的黄。

沈雾和陆沉舟沿着防波堤走到灯塔下。灯塔已经停用三年，铁门上的锁锈得不成样子，陆沉舟用带来的工具撬了几下才把它打开。

塔里的空气又冷又咸，楼梯盘旋向上，每一级都积着细沙。他们一直爬到塔顶的灯室，那盏巨大的透镜蒙着灰，像一只闭上的眼睛。

“守灯日志应该在这里。”沈雾在角落的木柜里翻找，终于摸出一本硬壳笔记本。

日志的最后一页停在九月十七日。可就在这一页之后，有几页被人整齐地撕掉了，留下的缺口像一道无声的伤口。

“正好是灯灭的那一晚。”陆沉舟低声说。

沈雾把日志凑到灯下，念出最后一行：“今晚雾比往年沉，钟声又响了。我得下去看看。如果我没回来，告诉小雾，那封信不是她写的——”

字迹到这里突然中断，纸页边缘有一道被水泡过的痕迹。

“小雾”是她的小名。沈雾握着日志的手有些发抖。

就在这时，楼梯下传来一阵极轻的脚步声。两人同时屏住呼吸。一个穿着旧雨衣的女孩从拐角处走出来，十七八岁的样子，头发湿漉漉地贴在脸侧。她一点也不怕生，歪着头看了看他们，忽然轻轻唱起一首童谣：

“雾里灯，港口船，无主信寄给不归人……”

沈雾怔住了。这首童谣，林晚小时候也唱过。

“你是谁？”陆沉舟上前一步，挡在沈雾身前。

女孩抬头看了他一眼：“我叫苏白。我在这儿等一个人，等了三年。”

“等谁？”

“等灯塔再亮起来。”苏白说完，目光落到沈雾手里的日志上，“你们拿了不该拿的东西。周伯把茶叶罐藏得那么深，你们却只找到了这个。”

说完，她把一枚同样印着逆潮钟的火漆放在窗台上，转身消失在雾里。

沈雾追到楼梯口，楼下空无一人，只有那首童谣的尾音在塔壁间盘绕。她回头看了一眼那枚火漆——空的，里面没有信，只有一张折得很小的纸条。

纸条上写着：九月十七日，望潮号，九个人。
"""

CHAPTER_4 = """# 第4章 茶叶罐里的信

从灯塔回来已是深夜。沈雾没有回家，直接去了邮局。

周伯还在死信房，桌上摆着一只掉了漆的铁皮茶叶罐。他像是早就知道她会回来，把茶缸往旁边挪了挪，指了指对面的椅子。

“问吧。”

“十二年前，望潮号上到底发生了什么？”沈雾把那枚空火漆放在桌上，“还有这封信，为什么寄信人是我？”

周伯拧开茶叶罐的盖子，从里面取出一沓用麻绳捆好的信。最上面那封已经泛黄，封口的火漆和沈雾手里的一模一样。

“你父亲出事前一晚，把这罐信交给我保管。”周伯说，“他让我等到有人拿着逆潮钟的火漆来找我，再交出去。我没想到，这一等就是十二年。”

“那次海难不是意外，对吗？”

周伯点了点头：“望潮号运的是港务局从外海捞上来的东西。陈怀安亲自下的封口令。那晚海难，船上死了七个人，一个都没回来。”

“陈怀安……”陆沉舟念着这个名字，脸色沉下来。他是港务局的局长，也是半年前签下陆沉舟停职通知的人。

“那林晚呢？”沈雾问，“她也是因为知道了什么才失踪的吗？”

周伯沉默了很久。他从信堆最底下抽出一封没有封口的信：“林晚失踪前一天，把这个交给了我。她说，如果她没能回来，就让我转交给你。”

沈雾拆开信。信纸上是林晚熟悉的字迹：

“小雾：如果你看到这封信，说明灯又灭了。别相信港务局给的任何日期。九月十七日那天晚上，我在塔上看见的，不止一艘船。”

窗外，雾气把路灯吞得一干二净。远处的海面上，传来若有若无的一声钟响。

周伯端起茶缸，手却抖得厉害：“那孩子走之前说，她会在雾季结束前回来。可已经过去三年了。”

沈雾把那封信贴在心口，忽然想起苏白留下的那张纸条。她抬头看向陆沉舟：“明天，我们去查望潮号那天登记的船员名单。”

陆沉舟看着手里的旧信，慢慢点了点头。
"""


def _dump(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def _characters_json() -> dict:
    return {
        "title": TITLE,
        "source": "人物设定.md",
        "updated_at": UPDATED_AT,
        "characters": [
            {
                "id": "shen_wu",
                "name": "沈雾",
                "aliases": ["小雾"],
                "role": "主角",
                "age": "22",
                "identity": "雾港邮局投递员",
                "appearance": "个子不高，常穿洗得发白的邮局制服，斜挎一只蓝线邮包",
                "personality": ["坚韧", "好奇", "嘴硬心软"],
                "motivation": "查明好友林晚失踪的真相，也想弄明白父亲的过去",
                "secret": "父亲沈望是十二年前望潮号海难的失踪者之一",
                "arc": "从逃避父亲失踪的真相，到主动追查雾港旧案",
                "tags": ["主角", "邮局"],
                "first_chapter": 1,
                "status": "active",
            },
            {
                "id": "lu_chenzhou",
                "name": "陆沉舟",
                "aliases": [],
                "role": "调查员",
                "age": "28",
                "identity": "港务局调查员，半年前被停职",
                "appearance": "白衬衫，袖口常卷到小臂，随身带一只旧皮包",
                "personality": ["冷静", "克制", "讲证据"],
                "motivation": "查清望潮号海难被掩盖的真相",
                "secret": "停职通知是陈怀安亲自签发的",
                "arc": "从独来独往到愿意与沈雾并肩",
                "tags": ["调查员", "港务局"],
                "first_chapter": 2,
                "status": "active",
            },
            {
                "id": "lin_wan",
                "name": "林晚",
                "aliases": [],
                "role": "灯塔看守人",
                "age": "24",
                "identity": "雾港灯塔最后一位正式看守人",
                "appearance": "头发总被海风吹乱，习惯穿深色外套",
                "personality": ["沉静", "执拗", "守信"],
                "motivation": "守住灯塔的灯",
                "secret": "失踪前把书信和守灯日志托付给周伯",
                "arc": "三年前失踪，真相将在第七章揭晓",
                "tags": ["灯塔", "失踪者"],
                "first_chapter": 1,
                "status": "missing",
            },
            {
                "id": "chen_huai_an",
                "name": "陈怀安",
                "aliases": ["陈局长"],
                "role": "港务局局长",
                "age": "50",
                "identity": "雾港港务局局长",
                "appearance": "衣着考究，常戴一副细框眼镜",
                "personality": ["体面", "儒雅", "善于用规矩压人"],
                "motivation": "维持港口秩序，掩盖望潮号事故",
                "secret": "十二年前下令封存望潮号记录，半年前签发陆沉舟停职通知",
                "arc": "从幕后施压到第八章正面败露",
                "tags": ["反派", "港务局"],
                "first_chapter": 4,
                "status": "active",
            },
            {
                "id": "zhou_bo",
                "name": "周伯",
                "aliases": [],
                "role": "档案员",
                "age": "63",
                "identity": "雾港邮局死信房老档案员",
                "appearance": "老花镜滑在鼻尖，搪瓷茶缸不离手",
                "personality": ["慢条斯理", "讲规矩", "心软"],
                "motivation": "守住对老友沈望的承诺",
                "secret": "替沈望藏了一只铁皮茶叶罐，里面是望潮号相关旧信",
                "arc": "从沉默守密到交出旧信",
                "tags": ["邮局", "引路人"],
                "first_chapter": 1,
                "status": "active",
            },
            {
                "id": "su_bai",
                "name": "苏白",
                "aliases": [],
                "role": "神秘少女",
                "age": "17",
                "identity": "雾中渡口摆渡人的养女",
                "appearance": "常穿旧雨衣，头发总是湿的",
                "personality": ["直接", "古怪", "不按常理出牌"],
                "motivation": "等灯塔重新亮起来，等林晚回来",
                "secret": "林晚曾救过她，她一直把林晚当姐姐",
                "arc": "从旁观者到带众人穿过雾中渡口",
                "tags": ["渡口", "关键人物"],
                "first_chapter": 3,
                "status": "active",
            },
        ],
        "relationships": [
            {"from": "shen_wu", "to": "lin_wan", "type": "挚友", "note": "少年时约定一起守夜看灯", "since_chapter": 1},
            {"from": "shen_wu", "to": "lu_chenzhou", "type": "搭档", "note": "从互相戒备到一起查案", "since_chapter": 2},
            {"from": "shen_wu", "to": "zhou_bo", "type": "师徒", "note": "上下级，也是引路人", "since_chapter": 1},
            {"from": "lu_chenzhou", "to": "chen_huai_an", "type": "上下级", "note": "陈怀安签发了他的停职通知，他暗中调查对方", "since_chapter": 2},
            {"from": "zhou_bo", "to": "shen_wu", "type": "故人之女", "note": "与沈雾的父亲沈望是老同事", "since_chapter": 1},
            {"from": "su_bai", "to": "lin_wan", "type": "守护", "note": "被林晚救过的少女，把林晚当姐姐", "since_chapter": 3},
        ],
    }


def _world_json() -> dict:
    return {
        "title": TITLE,
        "source": "世界观.md",
        "updated_at": UPDATED_AT,
        "summary": "雾港是一座每年十月进入雾季的海港城市；雾季的雾里藏着另一条航道，旧钟楼与外海钟声预示着逆潮。",
        "sections": [
            {
                "id": "geography",
                "title": "雾港与雾季",
                "items": [
                    "雾港是旧河口上的海港城市，经济依赖海运与渔业。",
                    "每年十月到次年一月为雾季，傍晚起浓雾漫城，能见度不到十米。",
                    "雾季期间港务局实施夜航管制。",
                ],
            },
            {
                "id": "climax_rules",
                "title": "雾季与逆潮规则",
                "items": [
                    "雾里藏着另一条航道，只有听见钟声的人才能找到。",
                    "旧钟楼与灯塔是两处报时点；雾夜听到外海钟声说明逆潮出现。",
                    "逆潮时船只偏离航线，十二年前望潮号因此失事。",
                    "灯塔有三盏灯：主灯、副灯、应急灯；三盏全灭时雾里会「吐出」不属于这个世界的船。",
                ],
            },
            {
                "id": "factions",
                "title": "势力与机构",
                "items": [
                    {"name": "雾港邮局", "desc": "负责全城信件投递与死信归档，死信房保存几十年无主信。"},
                    {"name": "港务局", "desc": "管理航道、船舶登记与夜航许可，局长陈怀安，十二年来封锁望潮号档案。"},
                    {"name": "灯塔管理所", "desc": "三年前并入港务局，林晚是最后一位正式看守人。"},
                ],
            },
            {
                "id": "locations",
                "title": "重要地点",
                "items": [
                    {"name": "死信房", "desc": "邮局最深处的档案间，按年份分格存放无主信。"},
                    {"name": "旧码头", "desc": "港务局所在地，尽头可以望见外海。"},
                    {"name": "雾港灯塔", "desc": "停用三年的白色灯塔，沈望曾任灯手。"},
                    {"name": "旧钟楼", "desc": "港务局后院，钟面可逆行，是逆潮的报时器。"},
                    {"name": "雾中渡口", "desc": "老渡口，雾季会出现不在时刻表上的渡船。"},
                ],
            },
            {
                "id": "history",
                "title": "历史事件",
                "items": [
                    "十二年前望潮号海难：官方记录七人失踪，实际九人遇难，包括灯塔灯手沈望；报告事后被港务局修改。",
                    "三年前灯灭之夜：灯塔主灯熄灭，看守人林晚失踪并被宣告死亡。",
                ],
            },
        ],
        "facts": [
            {"key": "雾季", "value": "每年十月到次年一月"},
            {"key": "望潮号遇难人数", "value": "9 人（官方记录为 7 人）"},
            {"key": "灯灭之夜", "value": "三年前九月十七日"},
            {"key": "逆潮钟", "value": "旧钟楼报时机关，指针逆行即逆潮"},
        ],
    }


def _timeline_json() -> dict:
    return {
        "title": TITLE,
        "updated_at": UPDATED_AT,
        "events": [
            {
                "id": "T-01",
                "when": "十二年前",
                "chapter": None,
                "title": "望潮号海难",
                "description": "望潮号在雾季夜航触礁，实际九人遇难，包括灯塔灯手沈望；港务局修改报告并封存档案。",
                "characters": ["shen_wu", "zhou_bo", "chen_huai_an"],
                "status": "背景",
            },
            {
                "id": "T-02",
                "when": "三年前九月十七日",
                "chapter": None,
                "title": "灯灭之夜",
                "description": "灯塔主灯熄灭，看守人林晚失踪；官方宣告其死亡，失踪前将书信与守灯日志托付周伯。",
                "characters": ["lin_wan", "zhou_bo", "su_bai"],
                "status": "背景",
            },
            {
                "id": "T-03",
                "when": "现在 · 十月",
                "chapter": 1,
                "title": "无主信出现",
                "description": "沈雾在死信房发现寄给林晚、寄信人是自己的无主信，火漆为逆潮钟。",
                "characters": ["shen_wu", "zhou_bo"],
                "status": "已发生",
            },
            {
                "id": "T-04",
                "when": "次日",
                "chapter": 2,
                "title": "夜探旧档案室",
                "description": "沈雾与陆沉舟在旧档案室发现十二年前的调查报告被刮去日期。",
                "characters": ["shen_wu", "lu_chenzhou"],
                "status": "已发生",
            },
            {
                "id": "T-05",
                "when": "当晚",
                "chapter": 3,
                "title": "灯塔日志与苏白",
                "description": "两人找到林晚被撕去数页的守灯日志，遇见神秘少女苏白，得到纸条「九月十七日，望潮号，九个人」。",
                "characters": ["shen_wu", "lu_chenzhou", "su_bai", "lin_wan"],
                "status": "已发生",
            },
            {
                "id": "T-06",
                "when": "深夜",
                "chapter": 4,
                "title": "茶叶罐里的信",
                "description": "周伯交出沈望留下的旧信与林晚的留言，矛头指向陈怀安。",
                "characters": ["shen_wu", "lu_chenzhou", "zhou_bo", "chen_huai_an"],
                "status": "已发生",
            },
            {
                "id": "T-07",
                "when": "待续",
                "chapter": 5,
                "title": "停职调查员",
                "description": "陈怀安施压，陆沉舟停职身份暴露，二人转入暗查。",
                "characters": ["shen_wu", "lu_chenzhou", "chen_huai_an"],
                "status": "计划",
            },
        ],
    }


def _foreshadowing_json() -> dict:
    return {
        "title": TITLE,
        "updated_at": UPDATED_AT,
        "items": [
            {
                "id": "F-01",
                "title": "逆潮钟火漆",
                "planted_chapter": 1,
                "planted_quote": "钟面里的指针逆着方向，正指向十二点",
                "payoff_chapter": 6,
                "status": "open",
                "note": "旧钟楼在雾夜再次逆行时回收，关联十二年前乘船名单。",
            },
            {
                "id": "F-02",
                "title": "守灯日志缺失的九月十七日",
                "planted_chapter": 3,
                "planted_quote": "有几页被人整齐地撕掉了",
                "payoff_chapter": 5,
                "status": "open",
                "note": "缺失的几页记录了当晚灯塔看到的两艘船。",
            },
            {
                "id": "F-03",
                "title": "周伯的茶叶罐",
                "planted_chapter": 1,
                "planted_quote": "周伯端着搪瓷茶缸慢悠悠出来",
                "payoff_chapter": 4,
                "status": "resolved",
                "note": "茶叶罐里藏着沈望留下的旧信。",
            },
            {
                "id": "F-04",
                "title": "渡口童谣",
                "planted_chapter": 3,
                "planted_quote": "雾里灯，港口船，无主信寄给不归人",
                "payoff_chapter": 7,
                "status": "open",
                "note": "童谣指向雾中渡口那班不在时刻表上的船。",
            },
            {
                "id": "F-05",
                "title": "沈雾的蓝线邮包",
                "planted_chapter": 2,
                "planted_quote": "包带内侧缝着一块早已褪色的小布标",
                "payoff_chapter": 8,
                "status": "open",
                "note": "布标里藏着沈望留下的灯塔备用钥匙。",
            },
        ],
    }


def _review_json() -> dict:
    return {
        "title": TITLE,
        "generated_at": UPDATED_AT,
        "by": "审稿",
        "summary": {"total": 4, "open": 3, "fixed": 1, "errors": 1, "warnings": 2, "suggestions": 1},
        "issues": [
            {
                "id": "R-001",
                "severity": "error",
                "type": "设定一致性",
                "chapter": 4,
                "path": "章节/第4章.md",
                "quote": "那晚海难，船上死了七个人，一个都没回来。",
                "description": "世界观、第2章和第3章纸条都写明望潮号实际九人遇难、官方记录才是七人；第4章周伯却直接把七人当成事实，与设定及前文矛盾。",
                "suggestion": "改为「官方报告写的是七个人，可你父亲告诉我，那晚船上有九个人没有回来」。",
                "status": "open",
                "created_at": "2026-12-30 09:40:00",
            },
            {
                "id": "R-002",
                "severity": "warning",
                "type": "人物动机",
                "chapter": 3,
                "path": "章节/第3章.md",
                "quote": "周伯把茶叶罐藏得那么深，你们却只找到了这个。",
                "description": "苏白初次登场就知道周伯藏茶叶罐的事，但人物设定里她与周伯没有交集，前文也没有她去邮局的铺垫。",
                "suggestion": "补一句她曾跟踪周伯或从林晚那里听说过茶叶罐，或者删掉这句台词。",
                "status": "open",
                "created_at": "2026-12-30 09:41:00",
            },
            {
                "id": "R-003",
                "severity": "warning",
                "type": "人物设定冲突",
                "chapter": 2,
                "path": "章节/第2章.md",
                "quote": "档案室归港务局管，我归港务局管。",
                "description": "陆沉舟在人物设定里半年前已被停职，这里却持有港务局旧档案室的新锁钥匙，且回答得过于含糊。",
                "suggestion": "补一句钥匙的来历（例如停职前偷偷配了一把），或让他改用工具撬锁。",
                "status": "open",
                "created_at": "2026-12-30 09:42:00",
            },
            {
                "id": "R-004",
                "severity": "suggestion",
                "type": "文字表达",
                "chapter": 1,
                "path": "章节/第1章.md",
                "quote": "像一排插在雾里的黑色钉子",
                "description": "开篇比喻偏硬，和整体偏冷的海港氛围不太贴。",
                "suggestion": "已改为「像一排泡在奶白雾气里的旧木桩」。",
                "status": "fixed",
                "created_at": "2026-12-30 09:30:00",
                "resolved_at": "2026-12-30 09:35:00",
            },
        ],
    }


def _chapter_cards() -> list[dict]:
    cards = [
        {
            "chapter": 1,
            "title": "无主来信",
            "filename": "章节/第1章.md",
            "status": "reviewed",
            "target_words": 1200,
            "goal": "建立雾港与死信房的日常，让沈雾发现收信人是林晚、寄信人是自己的无主信。",
            "conflict": "沈雾想知道信的来历，周伯却明显知情并想把它压回档案室。",
            "characters": ["shen_wu", "zhou_bo"],
            "foreshadowing": ["F-01", "F-03"],
            "scenes": [
                "雾季傍晚，沈雾在死信房整理退回的信",
                "发现无主信与逆潮钟火漆",
                "周伯避而不谈，信背面写着「别让灯灭第三次」",
            ],
            "updated_at": UPDATED_AT,
        },
        {
            "chapter": 2,
            "title": "潮汐钟",
            "filename": "章节/第2章.md",
            "status": "reviewed",
            "target_words": 1200,
            "goal": "引入陆沉舟与十二年前的望潮号海难，让两人结成临时同盟。",
            "conflict": "陆沉舟不愿透露自己查案的原因；港务局旧档案室记录被人动过手脚。",
            "characters": ["shen_wu", "lu_chenzhou"],
            "foreshadowing": ["F-05"],
            "scenes": [
                "沈雾到港务局找陆沉舟",
                "旧剪报揭开望潮号与沈望",
                "夜探旧档案室，报告日期被刮掉",
            ],
            "updated_at": UPDATED_AT,
        },
        {
            "chapter": 3,
            "title": "灯塔日志",
            "filename": "章节/第3章.md",
            "status": "reviewed",
            "target_words": 1300,
            "goal": "在灯塔找到林晚被撕页的守灯日志，让苏白登场并抛出新线索。",
            "conflict": "灯塔停用三年、线索残缺；苏白来历不明，对二人的态度若即若离。",
            "characters": ["shen_wu", "lu_chenzhou", "su_bai", "lin_wan"],
            "foreshadowing": ["F-02", "F-04"],
            "scenes": [
                "夜登停用的雾港灯塔",
                "找到缺失数页的守灯日志与林晚留言",
                "苏白唱歌谣、留下空火漆与纸条",
            ],
            "updated_at": UPDATED_AT,
        },
        {
            "chapter": 4,
            "title": "茶叶罐里的信",
            "filename": "章节/第4章.md",
            "status": "draft",
            "target_words": 1300,
            "goal": "让周伯交出沈望的旧信与林晚留言，把矛头正式指向陈怀安。",
            "conflict": "周伯守了十二年的秘密与对沈雾的愧疚；陈怀安的名字浮出水面。",
            "characters": ["shen_wu", "lu_chenzhou", "zhou_bo", "chen_huai_an"],
            "foreshadowing": ["F-03"],
            "scenes": [
                "深夜回邮局找周伯",
                "茶叶罐里的旧信与十二年真相",
                "林晚的留言与下一章目标：船员名单",
            ],
            "updated_at": UPDATED_AT,
        },
        {
            "chapter": 5,
            "title": "停职调查员",
            "filename": "章节/第5章.md",
            "status": "planned",
            "target_words": 1500,
            "goal": "陈怀安察觉调查，陆沉舟停职身份暴露；二人被迫转入暗查。",
            "conflict": "陈怀安以复职为条件逼陆沉舟交出无主信；沈雾在交出信与继续追查之间抉择。",
            "characters": ["shen_wu", "lu_chenzhou", "chen_huai_an"],
            "foreshadowing": ["F-02"],
            "scenes": [
                "港务局内部有人告密",
                "陈怀安约谈陆沉舟",
                "二人决定去查十二年前的乘船名单",
            ],
            "updated_at": UPDATED_AT,
        },
    ]
    for card in cards:
        card["id"] = f"card-{card['chapter']}"
        card["notes"] = "由大纲拆出的章节写作卡，写作时严格按目标、冲突与场景推进。"
    return cards


def _seed_content(folder: Path) -> None:
    save_chapter_settings(folder, 120000)

    write_shared_file(folder, "大纲.md", OUTLINE, "大纲", "完成全书大纲与八章分章安排")
    write_shared_file(folder, "世界观.md", WORLD, "世界观", "完成雾港、雾季规则、机构与历史设定")
    write_shared_file(folder, "人物设定.md", CHARACTERS_DRAFT, "人物设定", "起草主要人物")
    write_shared_file(folder, "人物设定.md", CHARACTERS, "人物设定", "补充六位主要人物与人物关系")

    write_shared_file(folder, "章节/第1章.md", CHAPTER_1_DRAFT, "分章节写作", "完成第1章初稿")
    write_shared_file(folder, "章节/第1章.md", CHAPTER_1, "分章节写作", "按审稿建议修订第1章开篇比喻")
    save_chapter_content(
        folder,
        "章节/第1章.md",
        CHAPTER_1.replace("“又是三封查无此人。”她朝里间喊了一声。", "“又是三封查无此人。”她朝里间喊了一声，把邮包往肩上一提。"),
        None,
    )
    write_shared_file(folder, "章节/第2章.md", CHAPTER_2, "分章节写作", "完成第2章正文")
    write_shared_file(folder, "章节/第3章.md", CHAPTER_3, "分章节写作", "完成第3章正文")
    write_shared_file(folder, "章节/第4章.md", CHAPTER_4, "分章节写作", "完成第4章正文")
    write_shared_file(folder, "章节/目录.md", TOC, "分章节写作", "更新章节目录")

    settings_dir = folder / "设定"
    settings_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_text(settings_dir / "人物.json", _dump(_characters_json()))
    atomic_write_text(settings_dir / "世界观.json", _dump(_world_json()))
    atomic_write_text(settings_dir / "时间线.json", _dump(_timeline_json()))
    atomic_write_text(settings_dir / "伏笔.json", _dump(_foreshadowing_json()))
    append_changelog(folder, "系统", "整理设定：从共享资料生成人物、世界观、时间线、伏笔结构化视图")

    for card in _chapter_cards():
        atomic_write_text(folder / "章节" / f"第{card['chapter']}章.card.json", _dump(card))
    append_changelog(folder, "大纲", "生成第1–5章章节写作卡（第5章待写）")

    atomic_write_text(folder / "审稿报告.json", _dump(_review_json()))
    append_changelog(folder, "审稿", "生成审稿报告：4 条问题（3 条待处理，1 条已修复）")

    main_turn = "seed-turn-main-001"
    append_history(
        folder,
        "main",
        "user",
        "我想写一个关于雾港邮差的故事，主角在死信房发现一封寄给自己的信。先帮我把大纲和人物定下来。",
        turn_id=main_turn,
    )
    append_history(
        folder,
        "main",
        "assistant",
        "全书大纲已完成并写入 大纲.md，按四卷八章安排；第一章「无主来信」已预留无主信、逆潮钟火漆和「别让灯灭第三次」三个钩子。",
        turn_id=main_turn,
        kind="subagent",
        agent_name="大纲",
    )
    append_history(
        folder,
        "main",
        "assistant",
        "主要人物已写入 人物设定.md：沈雾、陆沉舟、林晚、陈怀安、周伯、苏白，并补充了人物关系与成长线。",
        turn_id=main_turn,
        kind="subagent",
        agent_name="人物设定",
    )
    append_history(
        folder,
        "main",
        "assistant",
        "这一轮的设定工作完成了：大纲、世界观、人物设定都已写入共享资料。下一步可以让我安排「分章节写作」开始写第一章。",
        turn_id=main_turn,
        kind="final",
    )
    save_status(folder, "main", status="done", progress="", turn_id=main_turn)

    outline_turn = "delegated-seed-turn-main-001-outline"
    append_history(
        folder,
        "outline",
        "user",
        "我想写一个关于雾港邮差的故事，主角在死信房发现一封寄给自己的信。先帮我把大纲和人物定下来。",
        turn_id=outline_turn,
        kind="delegated",
        agent_name="主智能体",
    )
    append_history(
        folder,
        "outline",
        "assistant",
        "全书按四卷八章编排，已写入 大纲.md：第一卷无主信（1–4 章）、第二卷望潮号（5–8 章）。",
        turn_id=outline_turn,
        kind="final",
    )
    save_status(folder, "outline", status="done", progress="", turn_id=outline_turn)

    characters_turn = "delegated-seed-turn-main-001-characters"
    append_history(
        folder,
        "characters",
        "user",
        "我想写一个关于雾港邮差的故事，主角在死信房发现一封寄给自己的信。先帮我把大纲和人物定下来。",
        turn_id=characters_turn,
        kind="delegated",
        agent_name="主智能体",
    )
    append_history(
        folder,
        "characters",
        "assistant",
        "六位主要人物与人物关系已写入 人物设定.md，并补充了沈雾与林晚的旧约、陆沉舟的停职身份两条暗线。",
        turn_id=characters_turn,
        kind="final",
    )
    save_status(folder, "characters", status="done", progress="", turn_id=characters_turn)

    chapters_turn = "delegated-seed-turn-chapters-001"
    append_history(
        folder,
        "chapters",
        "user",
        "请续写第1章，按大纲与人物设定写出无主信出现的过程。",
        turn_id=chapters_turn,
        kind="delegated",
        agent_name="主智能体",
    )
    append_history(
        folder,
        "chapters",
        "assistant",
        "第1章《无主来信》已写入 章节/第1章.md，并按审稿建议修订了开篇比喻。",
        turn_id=chapters_turn,
        kind="final",
    )
    save_status(folder, "chapters", status="done", progress="", turn_id=chapters_turn)


def seed(data_dir: Path, username: str, password: str) -> dict:
    ensure_data_layout(data_dir)
    engine = make_engine(data_dir / "app.db")
    Base.metadata.create_all(engine)
    ensure_schema(engine)
    session_factory = make_session_factory(engine)

    with session_factory() as db:
        user = db.scalar(select(User).where(User.username == username))
        if user is None:
            user = User(username=username, password_hash=hash_password(password))
            db.add(user)
            db.commit()
            db.refresh(user)
        else:
            user.password_hash = hash_password(password)
            db.commit()
            db.refresh(user)
        ensure_user_dir(data_dir, user.id)

        old_novels = list(
            db.scalars(
                select(Novel).where(
                    Novel.owner_id == user.id,
                    Novel.title == TITLE,
                    Novel.deletion_requested_at.is_(None),
                )
            )
        )
        for old in old_novels:
            folder = resolve_novel_path(data_dir, user.id, old.id)
            shutil.rmtree(folder, ignore_errors=True)
            workspace.deleted_marker(folder).unlink(missing_ok=True)
            db.delete(old)
        if old_novels:
            db.commit()

        novel = Novel(title=TITLE, owner_id=user.id)
        db.add(novel)
        db.commit()
        db.refresh(novel)

        folder = bootstrap_novel(data_dir, user.id, novel.id, TITLE)
        _seed_content(folder)
        return {
            "user_id": user.id,
            "username": username,
            "password": password,
            "novel_id": novel.id,
            "folder": str(folder),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="生成演示小说《雾港来信》")
    parser.add_argument("--data-dir", default="", help="数据目录，默认使用项目配置的 DATA_DIR 或 data/")
    parser.add_argument("--username", default=DEFAULT_USERNAME)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    args = parser.parse_args()

    if args.data_dir:
        data_dir = Path(args.data_dir).expanduser().resolve()
    else:
        data_dir = Settings().resolved_data_dir()

    info = seed(data_dir, args.username.strip(), args.password)
    print("演示小说已生成")
    print(f"  账号：{info['username']}  密码：{info['password']}")
    print(f"  小说：《{TITLE}》  id={info['novel_id']}")
    print(f"  目录：{info['folder']}")


if __name__ == "__main__":
    main()
