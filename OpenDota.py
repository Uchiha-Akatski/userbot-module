# -- version --
__version__ = (2, 10, 5)
# -- version --

# meta developer: @Itachi_Uchiha_sss
# meta banner: https://t.me/Itachi_Uchiha_sss

import requests
from requests import RequestException
from .. import loader, utils
from telethon.tl.types import Message
from datetime import datetime, timezone, timedelta
import time
import asyncio
from html import escape
import re
import logging

logger = logging.getLogger(__name__)

API_URL = "https://api.opendota.com/api"


def _callback_handler(*args, **kwargs):
    """loader.callback_handler, если он есть в этом лоадере; иначе просто функция."""
    deco = getattr(loader, "callback_handler", None)
    if deco:
        return deco(*args, **kwargs)
    return lambda f: f


def _inline_handler(*args, **kwargs):
    """loader.inline_handler, если он есть в этом лоадере; иначе просто функция."""
    deco = getattr(loader, "inline_handler", None)
    if deco:
        return deco(*args, **kwargs)
    return lambda f: f


@loader.tds
class DotaStatsMod(loader.Module):
    strings = {"name": "OpenDota"}

    def _rich_enabled(self) -> bool:
        return bool(self.config["rich_mode"])

    async def _reply(self, message, rich, legacy, markup=None):
        """rich_mode = True — rich-формат (кнопки внутри html), False — обычное HTML-сообщение
        как раньше; в этом режиме кнопки берутся из markup (inline-кнопки)."""
        if self._rich_enabled():
            html = rich() if callable(rich) else rich
            if self.CLOSE_MARK in html:
                # callback-кнопки аккаунт отправить не может — шлём через inline-бота (работает в любом чате)
                sent, _err = await self._send_rich_via_inline(message, html)
                if sent:
                    return sent
                html = html.replace(self.CLOSE_MARK, "")
            return await utils.answer(message, rich_message=html)
        text = legacy() if callable(legacy) else legacy
        if markup:
            try:
                # держим форму живой как можно дольше, чтобы «Закрыть» работало и спустя время
                return await utils.answer(message, text, reply_markup=markup, ttl=60 * 60 * 24 * 7)
            except TypeError:
                return await utils.answer(message, text, reply_markup=markup)
        return await utils.answer(message, text, parse_mode="html")

    async def _rich(self, message, html: str, legacy=None, markup=None):
        if legacy is None:
            m = re.fullmatch(r"<p>(.*)</p>", html, flags=re.S)
            legacy = m.group(1) if m and "<p>" not in m.group(1) else html
        return await self._reply(message, html, legacy, markup)

    def _acc(self, pid):
        try:
            return self._to_account_id(int(pid))
        except (TypeError, ValueError):
            return pid

    def _btn_label(self, label: str) -> str:
        parts = re.split(r"(<tg-emoji[^>]*>.*?</tg-emoji>)", label, flags=re.S)
        return "".join(p if p.startswith("<tg-emoji") else escape(p) for p in parts)

    def _tg_btn(self, label: str, kind: str = "url", style: str = None, **attrs) -> str:
        style_attr = f' style="{style}"' if style else ""
        extra = "".join(f' {k}="{escape(str(v), quote=True)}"' for k, v in attrs.items())
        return f'<tg-button type="{kind}"{style_attr}{extra}>{self._btn_label(label)}</tg-button>'

    def _url_btn(self, label: str, url: str, style: str = None) -> str:
        return self._tg_btn(label, "url", style, url=url)

    def _copy_btn(self, label: str, text: str, style: str = None) -> str:
        return self._tg_btn(label, "copy_text", style, text=text)

    def _btn_row(self, *buttons, align: str = "center") -> str:
        return f'<tg-button-row align="{align}">' + "".join(buttons) + "</tg-button-row>"

    def _rich_note(self, text: str, emoji: str = None) -> str:
        icon = emoji or '<tg-emoji emoji-id="5390972675684337321">🤐</tg-emoji>'
        return f"<p>{icon} {text}</p>"

    def is_win(self, match):
        is_radiant = match["player_slot"] < 128
        return match["radiant_win"] == is_radiant

    def _extract_api_error(self, payload) -> str:
        if isinstance(payload, dict):
            for key in ("error", "message", "detail"):
                value = payload.get(key)
                if value:
                    return str(value)
        return f"unexpected response type: {type(payload).__name__}"

    def _get_json(self, path: str, *, params=None, timeout: int = 25, retries: int = 2):
        last_error = None

        for attempt in range(retries + 1):
            try:
                response = requests.get(
                    f"{API_URL}{path}",
                    params=params,
                    timeout=timeout,
                )
                response.raise_for_status()
                return response.json()
            except requests.Timeout as e:
                last_error = e
                if attempt == retries:
                    raise TimeoutError(
                        "OpenDota не ответил вовремя, попробуй ещё раз чуть позже"
                    ) from e
            except RequestException as e:
                raise ConnectionError(f"Ошибка запроса к OpenDota: {e}") from e

        raise ConnectionError(f"Ошибка запроса к OpenDota: {last_error}")

    async def _get_json_async(self, path: str, *, params=None, timeout: int = 25, retries: int = 2):
        return await asyncio.to_thread(
            self._get_json,
            path,
            params=params,
            timeout=timeout,
            retries=retries,
        )

    def _fetch_player_matches(self, player_id: int, limit: int = 40):
        payload = self._get_json(
            f"/players/{player_id}/matches",
            params={"limit": limit},
        )

        if not isinstance(payload, list):
            raise ValueError(
                f"OpenDota API returned {self._extract_api_error(payload)}"
            )

        return payload[:limit]

    async def _fetch_player_matches_async(self, player_id: int, limit: int = 40):
        return await asyncio.to_thread(
            self._fetch_player_matches,
            player_id,
            limit,
        )

    def _check_endpoint(self, url: str, *, params=None, timeout: int = 10) -> dict:
        started = time.time()
        try:
            response = requests.get(url, params=params, timeout=timeout)
            elapsed = round(time.time() - started, 2)
            return {
                "ok": response.ok,
                "status": response.status_code,
                "elapsed": elapsed,
            }
        except requests.Timeout:
            elapsed = round(time.time() - started, 2)
            return {
                "ok": False,
                "status": "timeout",
                "elapsed": elapsed,
                "error": "сервер не ответил вовремя",
            }
        except RequestException as e:
            elapsed = round(time.time() - started, 2)
            return {
                "ok": False,
                "status": "error",
                "elapsed": elapsed,
                "error": str(e),
            }

    async def _check_endpoint_async(self, url: str, *, params=None, timeout: int = 10) -> dict:
        return await asyncio.to_thread(
            self._check_endpoint,
            url,
            params=params,
            timeout=timeout,
        )

    def __init__(self):
        self._pages_cache = {}
        self._vs_cache = {}
        self.config = loader.ModuleConfig(
            loader.ConfigValue(
                "PLAYER_ID",
                None,
                "Steam ID игрока",
                validator=loader.validators.String()
            ),
            loader.ConfigValue(
                "TIMEZONE",
                0,
                "Часовой пояс (0=UTC+0, 1=UTC+1, 2=UTC+2, 3=UTC+3, 4=UTC+4, 5=UTC+5, 6=UTC+6, 7=UTC+7, 8=UTC+8, 9=UTC+9, 10=UTC+10, 11=UTC+11, 12=UTC+12, -1=UTC-1... -12=UTC-12)",
                validator=loader.validators.Choice([0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, -1, -2, -3, -4, -5, -6, -7, -8, -9, -10, -11, -12])
            ),
            loader.ConfigValue(
                "rich_mode",
                True,
                "Rich-формат ответов: True — включён, False — выключен (обычный вид сообщений)",
                validator=loader.validators.Boolean()
            )
        )
        self.heroes = {}
        self.items = {}
        self.item_emojis = {
            "Blink": '<tg-emoji emoji-id="5467710328080981143">🤩</tg-emoji>',
            "Black King Bar": '<tg-emoji emoji-id="5467828615775279955">🤩</tg-emoji>',
            "Ultimate Scepter": '<tg-emoji emoji-id="5467777522844327342">🤩</tg-emoji>',
            "Aghanims Scepter": '<tg-emoji emoji-id="5467777522844327342">🤩</tg-emoji>',
            "Aghanim's Scepter": '<tg-emoji emoji-id="5467777522844327342">🤩</tg-emoji>',
            "Power Treads": '<tg-emoji emoji-id="5467823212706421270">🤩</tg-emoji>',
            "Desolator": '<tg-emoji emoji-id="5467606626095619791">🤩</tg-emoji>',
            "Greater Crit": '<tg-emoji emoji-id="5467526443351170991">🤩</tg-emoji>',
            "Satanic": '<tg-emoji emoji-id="5467481238820381084">🤩</tg-emoji>',
            "Butterfly": '<tg-emoji emoji-id="5467628088047197171">🤩</tg-emoji>',
            "Assault": '<tg-emoji emoji-id="5467467786982809436">🤩</tg-emoji>',
            "Sheepstick": '<tg-emoji emoji-id="5467471613798669675">🤩</tg-emoji>',
            "Rapier": '<tg-emoji emoji-id="5469940176316816456">🤩</tg-emoji>',
            "Heart": '<tg-emoji emoji-id="5469829838606982639">🤩</tg-emoji>',
            "Heart Of Tarrasque": '<tg-emoji emoji-id="5469829838606982639">🤩</tg-emoji>',
            "Invis Sword": '<tg-emoji emoji-id="5469889422688278238">🤩</tg-emoji>',
            "Manta": '<tg-emoji emoji-id="5467786310347413191">🤩</tg-emoji>',
            "Sphere": '<tg-emoji emoji-id="5467841560806709776">🤩</tg-emoji>',
            "Moon Shard": '<tg-emoji emoji-id="5469874360237970537">🤩</tg-emoji>',
            "Crystalys": '<tg-emoji emoji-id="5467629917703264949">🤩</tg-emoji>',
            "Dragon Lance": '<tg-emoji emoji-id="5429427424850906507">🫤</tg-emoji>',
            "Skadi": '<tg-emoji emoji-id="5467912754184609175">🤩</tg-emoji>',
            "Mjollnir": '<tg-emoji emoji-id="5467553437220624541">🤩</tg-emoji>',
            "Eternal Shroud": '<tg-emoji emoji-id="5429168489862565021">🤤</tg-emoji>',
            "Radiance": '<tg-emoji emoji-id="5467917160821053680">🤩</tg-emoji>',
            "Bloodstone": '<tg-emoji emoji-id="5467872957017647753">🤩</tg-emoji>',
            "Vanguard": '<tg-emoji emoji-id="5467905512869745249">🤩</tg-emoji>',
            "Overwhelming Blink": '<tg-emoji emoji-id="5467811268402372102">🤩</tg-emoji>',
            "Force Staff": '<tg-emoji emoji-id="5467816044406004412">🤩</tg-emoji>',
            "Blade Mail": '<tg-emoji emoji-id="5467910258808610438">🤩</tg-emoji>',
            "Lotus Orb": '<tg-emoji emoji-id="5467854656161996490">🤩</tg-emoji>',
            "Diffusal Blade": '<tg-emoji emoji-id="5467589596550291093">🤩</tg-emoji>',
            "Disperser": '<tg-emoji emoji-id="5467511685843540004">🤩</tg-emoji>',
            "Silver Edge": '<tg-emoji emoji-id="5467413421286774948">🤩</tg-emoji>',
            "Solar Crest": '<tg-emoji emoji-id="5470022991876216864">🤩</tg-emoji>',
            "Octarine Core": '<tg-emoji emoji-id="5469910390718616277">🤩</tg-emoji>',
            "Refresher": '<tg-emoji emoji-id="5467413301027691972">🤩</tg-emoji>',
            "Soul Ring": '<tg-emoji emoji-id="5467735694157831691">🤩</tg-emoji>',
            "Pipe": '<tg-emoji emoji-id="5467784545115857970">🤩</tg-emoji>',
            "Cyclone": '<tg-emoji emoji-id="5469770533698556516">🤩</tg-emoji>',
            "Wind Waker": '<tg-emoji emoji-id="5467755674345690984">🤩</tg-emoji>',
            "Hurricane Pike": '<tg-emoji emoji-id="5429505296902945143">🤗</tg-emoji>',
            "Veil Of Discord": '<tg-emoji emoji-id="5467619223234698435">🤩</tg-emoji>',
            "Glimmer Cape": '<tg-emoji emoji-id="5467869675662631035">🤩</tg-emoji>',
            "Shadow Amulet": '<tg-emoji emoji-id="5467818432407819955">🤩</tg-emoji>',
            "Tranquil Boots": '<tg-emoji emoji-id="5467458642997434165">🤩</tg-emoji>',
            "Arcane Boots": '<tg-emoji emoji-id="5467688316373590211">🤩</tg-emoji>',
            "Travel Boots": '<tg-emoji emoji-id="5467854351219318497">🤩</tg-emoji>',
            "Travel Boots 2": '<tg-emoji emoji-id="5467653724706986524">🤩</tg-emoji>',
            "Boots": '<tg-emoji emoji-id="5429649362990960283">💜</tg-emoji>',
            "Phase Boots": '<tg-emoji emoji-id="5467564569775857363">🤩</tg-emoji>',
            "Mask Of Madness": '<tg-emoji emoji-id="5467883471097585936">🤩</tg-emoji>',
            "Ancient Janggo": '<tg-emoji emoji-id="5467804241835876590">🤩</tg-emoji>',
            "Boots Of Bearing": '<tg-emoji emoji-id="5467809013544541750">🤩</tg-emoji>',
            "Meteor Hammer": '<tg-emoji emoji-id="5469909724998687900">🤩</tg-emoji>',
            "Guardian Greaves": '<tg-emoji emoji-id="5427047918479642257">👇</tg-emoji>',
            "Ring Of Basilius": '<tg-emoji emoji-id="5467867145926891521">🤩</tg-emoji>',
            "Smoke Of Deceit": '<tg-emoji emoji-id="5467832077518921780">🤩</tg-emoji>',
            "Dust": '<tg-emoji emoji-id="5467852414189067273">🤩</tg-emoji>',
            "Bottle": '<tg-emoji emoji-id="5467423492985085154">🤩</tg-emoji>',
            "Magic Stick": '<tg-emoji emoji-id="5467520726749699871">🤩</tg-emoji>',
            "Holy Locket": '<tg-emoji emoji-id="5429324818082202689">🥹</tg-emoji>',
            "Magic Wand": '<tg-emoji emoji-id="5467791386998758693">🤩</tg-emoji>',
            "Aether Lens": '<tg-emoji emoji-id="5467863087182797856">🤩</tg-emoji>',
            "Swift Blink": '<tg-emoji emoji-id="5467512635031313209">🤩</tg-emoji>',
            "Null Talisman": '<tg-emoji emoji-id="5469971357779384692">🤩</tg-emoji>',
            "Bracer": '<tg-emoji emoji-id="5469634555033965479">🤩</tg-emoji>',
            "Wraith Band": '<tg-emoji emoji-id="5467754252711516912">🤩</tg-emoji>',
            "Soul Booster": '<tg-emoji emoji-id="5467565600568006619">🤩</tg-emoji>',
            "Kaya": '<tg-emoji emoji-id="5429406474000437184">👩‍❤️‍💋‍👨</tg-emoji>',
            "Yasha": '<tg-emoji emoji-id="5467560339233070091">🤩</tg-emoji>',
            "Sange And Yasha": '<tg-emoji emoji-id="5429589242038749865">🤚</tg-emoji>',
            "Orchid": '<tg-emoji emoji-id="5467520726749699874">🤩</tg-emoji>',
            "Bloodthorn": '<tg-emoji emoji-id="5467694776004401553">🤩</tg-emoji>',
            "Ethereal Blade": '<tg-emoji emoji-id="5467641462575358888">🤩</tg-emoji>',
            "Heavens Halberd": '<tg-emoji emoji-id="5467846439889558895">🤩</tg-emoji>',
            "Sange": '<tg-emoji emoji-id="5469885926584898014">🤩</tg-emoji>',
            "Urn Of Shadows": '<tg-emoji emoji-id="5467630226940910178">🤩</tg-emoji>',
            "Spirit Vessel": '<tg-emoji emoji-id="5429261402890079825">😩</tg-emoji>',
            "Crimson Guard": '<tg-emoji emoji-id="5470036121591240703">🤩</tg-emoji>',
            "Refresher Shard": '<tg-emoji emoji-id="5467436815973636888">🤩</tg-emoji>',
            "Echo Sabre": '<tg-emoji emoji-id="5429603432610695458">🤱</tg-emoji>',
            "Harpoon": '<tg-emoji emoji-id="5467597984621420624">🤩</tg-emoji>',
            "Arcane Blink": '<tg-emoji emoji-id="5467886499049528800">🤩</tg-emoji>',
            "Abaddon’s Aghanim’s Scepter": '<tg-emoji emoji-id="5469857141714083939">🤩</tg-emoji>',
            "Mekansm": '<tg-emoji emoji-id="5467932824566784067">🤩</tg-emoji>',
            "Rod Of Atos": '<tg-emoji emoji-id="5467818376573246343">🤩</tg-emoji>',
            "Kaya And Sange": '<tg-emoji emoji-id="5467789192270470219">🤩</tg-emoji>',
            "Phylactery": '<tg-emoji emoji-id="5208510580775737094">😎</tg-emoji>',
            "Angels Demise": '<tg-emoji emoji-id="5467410049737448975">🤩</tg-emoji>',
            "Bfury": '<tg-emoji emoji-id="5469748109674306463">🤩</tg-emoji>',
            "Monkey King Bar": '<tg-emoji emoji-id="5470163106594312935">🤩</tg-emoji>',
            "Hand Of Midas": '<tg-emoji emoji-id="5429484178548752495">🤡</tg-emoji>',
            "Basher": '<tg-emoji emoji-id="5469746426047125184">🤩</tg-emoji>',
            "Abyssal Blade": '<tg-emoji emoji-id="5467666536594431270">🤩</tg-emoji>',
            "Aeon Disk": '<tg-emoji emoji-id="5467791133595686879">🤩</tg-emoji>',
            "Armlet": '<tg-emoji emoji-id="5469824396883416139">🤩</tg-emoji>',
            "Witch Blade": '<tg-emoji emoji-id="5467826399572156107">🤩</tg-emoji>',
            "Devastator": '<tg-emoji emoji-id="5467805345642470314">🤩</tg-emoji>',
            "Revenants Brooch": '<tg-emoji emoji-id="5469908634076992123">🤩</tg-emoji>',
            "Ward Observer": '<tg-emoji emoji-id="5467632846870962993">🤩</tg-emoji>',
            "Ward Sentry": '<tg-emoji emoji-id="5467462169165586203">🤩</tg-emoji>',
            "Ward Dispenser": '<tg-emoji emoji-id="5469962815089431997">🤩</tg-emoji>',
            "Falcon Blade": '<tg-emoji emoji-id="5467861553879473110">🤩</tg-emoji>',
            "Mage Slayer": '<tg-emoji emoji-id="5470013504293461332">🤩</tg-emoji>',
            "Dagon": '<tg-emoji emoji-id="5467488218142235587">🤩</tg-emoji>',
            "Dagon 2": '<tg-emoji emoji-id="5469969296195082383">🤩</tg-emoji>',
            "Dagon 3": '<tg-emoji emoji-id="5469622112513709919">🤩</tg-emoji>',
            "Dagon 4": '<tg-emoji emoji-id="5469844480150492940">🤩</tg-emoji>',
            "Dagon 5": '<tg-emoji emoji-id="5469686244965374270">🤩</tg-emoji>',
            "Nullifier": '<tg-emoji emoji-id="5467639448235695534">🤩</tg-emoji>',
            "Helm Of The Dominator": '<tg-emoji emoji-id="5467464140555575688">🤩</tg-emoji>',
            "Helm Of The Overlord": '<tg-emoji emoji-id="5467741569673092276">🤩</tg-emoji>',
            "Maelstrom": '<tg-emoji emoji-id="5467923019156446536">🤩</tg-emoji>',
            "Ghost": '<tg-emoji emoji-id="5470035653439803744">🤩</tg-emoji>',
            "Quelling Blade": '<tg-emoji emoji-id="5467378189670046307">🤩</tg-emoji>',
            "Shivas Guard": '<tg-emoji emoji-id="5467835062521190904">🤩</tg-emoji>',
            "Infused Raindrop": '<tg-emoji emoji-id="5429589508326716866">💑</tg-emoji>',
            "Gem": '<tg-emoji emoji-id="5467526344566921150">🤩</tg-emoji>',
            "Yasha And Kaya": '<tg-emoji emoji-id="5429591746004680178">💤</tg-emoji>',
            "Lifesteal": '<tg-emoji emoji-id="5469950286669829137">🤩</tg-emoji>',
            "Lesser Crit": '<tg-emoji emoji-id="5467629917703264949">🤩</tg-emoji>',
            "Vladmir": '<tg-emoji emoji-id="5467690648540830431">🤩</tg-emoji>',
            "Orb Of Frost": '<tg-emoji emoji-id="5429604854244872076">😶‍🌫️</tg-emoji>',
            "Wind Lace": '<tg-emoji emoji-id="5429632793007129283">🤕</tg-emoji>',
            "Fluffy Hat": '<tg-emoji emoji-id="5429599227837712299">😑</tg-emoji>',
            "Blight Stone": '<tg-emoji emoji-id="5429570795154210156">👩‍🦰</tg-emoji>',
            "Mithril Hammer": '<tg-emoji emoji-id="5467426739980361549">🤩</tg-emoji>',
            "Ogre Axe": '<tg-emoji emoji-id="5467868851028908643">🤩</tg-emoji>',
            "Circlet": '<tg-emoji emoji-id="5440652308994098468">👹</tg-emoji>',
            "Cloak": '<tg-emoji emoji-id="5438211616518734925">🤢</tg-emoji>',
            "Clarity": '<tg-emoji emoji-id="5467785249490493699">🤩</tg-emoji>',
            "Ring Of Health": '<tg-emoji emoji-id="5467752805307539172">🤩</tg-emoji>',
            "Eagle": '<tg-emoji emoji-id="5467582647293204653">🤩</tg-emoji>',
            "Branches": '<tg-emoji emoji-id="5467442214747526492">🤩</tg-emoji>',
            "Robe": '<tg-emoji emoji-id="5467691451699716884">🤩</tg-emoji>',
            "Tango": '<tg-emoji emoji-id="5467809876832968643">🤩</tg-emoji>',
            "Tiara Of Selemene": '<tg-emoji emoji-id="5470172177565240449">🤩</tg-emoji>',
            "Aegis": '<tg-emoji emoji-id="5467744176718240540">🤩</tg-emoji>',
            "Vitality Booster": '<tg-emoji emoji-id="5467811242632567795">🤩</tg-emoji>',
            "Headdress": '<tg-emoji emoji-id="5467884171177255427">🤩</tg-emoji>',
            "Pers": '<tg-emoji emoji-id="5467634204080624390">🤩</tg-emoji>',
            "Relic": '<tg-emoji emoji-id="5467765355201976698">🤩</tg-emoji>',
            "Void Stone": '<tg-emoji emoji-id="5467395210625440792">🤩</tg-emoji>',
            "Ultimate Orb": '<tg-emoji emoji-id="5467578854837085359">🤩</tg-emoji>',
            "Gauntlets": '<tg-emoji emoji-id="5467430596860992009">🤩</tg-emoji>',
            "Point Booster": '<tg-emoji emoji-id="5467599337536119160">🤩</tg-emoji>',
            "Famango": '<tg-emoji emoji-id="5467577836929835133">🤩</tg-emoji>',
            "Platemail": '<tg-emoji emoji-id="5467920592499924802">🤩</tg-emoji>',
            "Orb Of Corrosion": '<tg-emoji emoji-id="5467924105783171604">🤩</tg-emoji>',
            "Blade Of Alacrity": '<tg-emoji emoji-id="5467464917944656239">🤩</tg-emoji>',
            "Cheese": '<tg-emoji emoji-id="5467903739048254682">🤩</tg-emoji>',
            "Gungir": '<tg-emoji emoji-id="5467458591457827736">🤩</tg-emoji>',
            "Staff Of Wizardry": '<tg-emoji emoji-id="5467822662950609346">🤩</tg-emoji>',
            "Diadem": '<tg-emoji emoji-id="5469685862713284861">🤩</tg-emoji>',
            "Blood Grenade": '<tg-emoji emoji-id="5280926765928193216">👨‍🦱</tg-emoji>',
            "Mystic Staff": '<tg-emoji emoji-id="5467388080979730073">🤩</tg-emoji>',
            "Gloves": '<tg-emoji emoji-id="5469841349119332616">🤩</tg-emoji>',
            "Broadsword": '<tg-emoji emoji-id="5467756065187716276">🤩</tg-emoji>',
            "Chainmail": '<tg-emoji emoji-id="5467372309859818911">🤩</tg-emoji>',
            "Energy Booster": '<tg-emoji emoji-id="5467828508401100211">🤩</tg-emoji>',
            "Cornucopia": '<tg-emoji emoji-id="5467743695681904292">🤩</tg-emoji>',
            "Blitz Knuckles": '<tg-emoji emoji-id="5467602112084990687">🤩</tg-emoji>',
            "Enchanted Mango": '<tg-emoji emoji-id="5467870783764192653">🤩</tg-emoji>',
            "Belt Of Strength": '<tg-emoji emoji-id="5467715709675001734">🤩</tg-emoji>',
            "Javelin": '<tg-emoji emoji-id="5467443365798766241">🤩</tg-emoji>',
            "Roshans Banner": '<tg-emoji emoji-id="5467430893213734638">🤩</tg-emoji>',
            "Slippers": '<tg-emoji emoji-id="5467824982232948778">🤩</tg-emoji>',
            "Hyperstone": '<tg-emoji emoji-id="5469995989416825772">🤩</tg-emoji>',
            "Ring Of Tarrasque": '<tg-emoji emoji-id="5467665836514761681">🤩</tg-emoji>',
            "Flask": '<tg-emoji emoji-id="5467399406808492353">🤩</tg-emoji>',
            "Faerie Fire": '<tg-emoji emoji-id="5314334224147322409">👩‍🦲</tg-emoji>',
            "Orb Of Venom": '<tg-emoji emoji-id="5469911017783841138">🤩</tg-emoji>',
            "Oblivion Staff": '<tg-emoji emoji-id="5467710761872678029">🤩</tg-emoji>',
            "Demon Edge": '<tg-emoji emoji-id="5469879359579903518">🤩</tg-emoji>',
            "Ring Of Protection": '<tg-emoji emoji-id="5467518867028859087">🤩</tg-emoji>',
            "Sobi Mask": '<tg-emoji emoji-id="5467627091614789052">🤩</tg-emoji>',
            "Buckler": '<tg-emoji emoji-id="5467614331266948301">🤩</tg-emoji>',
            "Greater Famango": '<tg-emoji emoji-id="5467476810709098517">🤩</tg-emoji>',
            "Consecrated Wraps": '<tg-emoji emoji-id="5341441218746293135">👘</tg-emoji>',
            "Ring Of Regen": '<tg-emoji emoji-id="5467603203006685200">🤩</tg-emoji>',
            "Hydras Breath": '<tg-emoji emoji-id="5343760363647178272">👲</tg-emoji>',
            "Essence Distiller": '<tg-emoji emoji-id="5341457728600577852">💨</tg-emoji>',
            "Chasm Stone": '<tg-emoji emoji-id="5346305063050580881">🤕</tg-emoji>',
            "Voodoo Mask": '<tg-emoji emoji-id="5467416891620352938">🤩</tg-emoji>',
            "Reaver": '<tg-emoji emoji-id="5346110470967303740">🥴</tg-emoji>',
            "Shawl": '<tg-emoji emoji-id="5346268319605383344">🕺</tg-emoji>',
            "Specialists Array": '<tg-emoji emoji-id="5341312588770743680">🧰</tg-emoji>',
            "Crellas Crozier": '<tg-emoji emoji-id="5341699256086465595">🧙</tg-emoji>',
            "Claymore": '<tg-emoji emoji-id="5467518123999517884">🤩</tg-emoji>',
            "Talisman Of Evasion": '<tg-emoji emoji-id="5469849462312556864">🤩</tg-emoji>',
            "Splintmail": '<tg-emoji emoji-id="5388862240424235116">🤎</tg-emoji>',
            "Crown": '<tg-emoji emoji-id="5467598594506775207">🤩</tg-emoji>',
            "Wizard Hat": '<tg-emoji emoji-id="5389046430096728598">🤍</tg-emoji>',
            "Foragers Mana": '<tg-emoji emoji-id="5389065267823282566">👩‍🍼</tg-emoji>',
            "Foragers Health": '<tg-emoji emoji-id="5389097630401859068">😐</tg-emoji>',
            "Bloodslinger": '<tg-emoji emoji-id="6048855493839954456">👍</tg-emoji>',
            "Quarterstaff": '<tg-emoji emoji-id="5467803829519015024">🤩</tg-emoji>',
            "Caduceus": '<tg-emoji emoji-id="6048875358063698230">👍</tg-emoji>',
            "Ristuls Devotion": '<tg-emoji emoji-id="6048604968397578132">👍</tg-emoji>',
            "Berserkers Sabatons": '<tg-emoji emoji-id="6050836130893406892">👍</tg-emoji>',
            "Skypiercer": '<tg-emoji emoji-id="6048641887936455478">👍</tg-emoji>',
            "Starforge": '<tg-emoji emoji-id="6048814983708417341">👍</tg-emoji>',
            "Horn Of Battle Greater": '<tg-emoji emoji-id="5474502947708645623">⭐️</tg-emoji>'
        }
        self.rank_emojis = {
            "Herald": '<tg-emoji emoji-id="5963157659195542640">🎖</tg-emoji>',
            "Guardian": '<tg-emoji emoji-id="5963215018483780860">🎖</tg-emoji>',
            "Crusader": '<tg-emoji emoji-id="5960576663023523045">🎖</tg-emoji>',
            "Archon": '<tg-emoji emoji-id="5963052342302477581">🎖</tg-emoji>',
            "Legend": '<tg-emoji emoji-id="5963061984504056919">🎖</tg-emoji>',
            "Ancient": '<tg-emoji emoji-id="5963027435787127662">🎖</tg-emoji>',
            "Divine": '<tg-emoji emoji-id="5963113657255594572">🎖</tg-emoji>',
            "Immortal": '<tg-emoji emoji-id="5960656609544768701">🎖</tg-emoji>'
        }
        self.hero_emojis = {
            "Anti-Mage": '<tg-emoji emoji-id="6062179938386055768">🟢</tg-emoji>',
            "Axe": '<tg-emoji emoji-id="6061943874098564891">🔴</tg-emoji>',
            "Juggernaut": '<tg-emoji emoji-id="6064624766914924449">🟢</tg-emoji>',
            "Pudge": '<tg-emoji emoji-id="6062065073780690927">🔴</tg-emoji>',
            "Invoker": '<tg-emoji emoji-id="6062314229128499676">📚</tg-emoji>',
            "Bane": '<tg-emoji emoji-id="6062010952897793745">📚</tg-emoji>',
            "Bloodseeker": '<tg-emoji emoji-id="6062032122791598368">🟢</tg-emoji>',
            "Crystal Maiden": '<tg-emoji emoji-id="6064219008469569795">🔵</tg-emoji>',
            "Drow Ranger": '<tg-emoji emoji-id="6061854143641816935">🟢</tg-emoji>',
            "Earthshaker": '<tg-emoji emoji-id="6062153554401955565">🔴</tg-emoji>',
            "Mirana": '<tg-emoji emoji-id="6062297886777937723">🟢</tg-emoji>',
            "Morphling": '<tg-emoji emoji-id="6064443858597449152">🟢</tg-emoji>',
            "Shadow Fiend": '<tg-emoji emoji-id="6064205264574222013">🟢</tg-emoji>',
            "Phantom Lancer": '<tg-emoji emoji-id="6061901993872462041">🟢</tg-emoji>',
            "Puck": '<tg-emoji emoji-id="6062166374879335422">🔵</tg-emoji>',
            "Razor": '<tg-emoji emoji-id="6062104175162954182">🟢</tg-emoji>',
            "Sand King": '<tg-emoji emoji-id="6064151371324592043">📚</tg-emoji>',
            "Storm Spirit": '<tg-emoji emoji-id="6061887283609474004">🔵</tg-emoji>',
            "Sven": '<tg-emoji emoji-id="6062262753945457249">🔴</tg-emoji>',
            "Tiny": '<tg-emoji emoji-id="6061984912511078154">🔴</tg-emoji>',
            "Vengeful Spirit": '<tg-emoji emoji-id="6064293105245359489">📚</tg-emoji>',
            "Windranger": '<tg-emoji emoji-id="6064229565499182127">📚</tg-emoji>',
            "Zeus": '<tg-emoji emoji-id="6062297027784480121">🔵</tg-emoji>',
            "Kunkka": '<tg-emoji emoji-id="6062241455202635774">🔴</tg-emoji>',
            "Lina": '<tg-emoji emoji-id="6064308803350826942">🔵</tg-emoji>',
            "Lion": '<tg-emoji emoji-id="6064289772350737513">🔵</tg-emoji>',
            "Shadow Shaman": '<tg-emoji emoji-id="6064493624383508136">🔵</tg-emoji>',
            "Slardar": '<tg-emoji emoji-id="6062362513150843237">🔴</tg-emoji>',
            "Tidehunter": '<tg-emoji emoji-id="6064434495568743878">🔴</tg-emoji>',
            "Witch Doctor": '<tg-emoji emoji-id="6064291872589746598">🔵</tg-emoji>',
            "Lich": '<tg-emoji emoji-id="6062058639919682717">🔵</tg-emoji>',
            "Riki": '<tg-emoji emoji-id="6062018357421412977">🟢</tg-emoji>',
            "Enigma": '<tg-emoji emoji-id="6062003333625811037">📚</tg-emoji>',
            "Tinker": '<tg-emoji emoji-id="6062141403939475826">🔵</tg-emoji>',
            "Sniper": '<tg-emoji emoji-id="6064553891364605714">🟢</tg-emoji>',
            "Necrophos": '<tg-emoji emoji-id="6062095984660319884">🔵</tg-emoji>',
            "Warlock": '<tg-emoji emoji-id="6062060237647516154">🔵</tg-emoji>',
            "Beastmaster": '<tg-emoji emoji-id="6062239913309376880">📚</tg-emoji>',
            "Queen of Pain": '<tg-emoji emoji-id="6064401802277686782">🔵</tg-emoji>',
            "Venomancer": '<tg-emoji emoji-id="6062083580794772209">📚</tg-emoji>',
            "Faceless Void": '<tg-emoji emoji-id="6061881588482838965">🟢</tg-emoji>',
            "Wraith King": '<tg-emoji emoji-id="6064260386184499015">🔴</tg-emoji>',
            "Death Prophet": '<tg-emoji emoji-id="6064637574507400571">🔵</tg-emoji>',
            "Phantom Assassin": '<tg-emoji emoji-id="6064314197829751274">🟢</tg-emoji>',
            "Pugna": '<tg-emoji emoji-id="6062085620904235332">🔵</tg-emoji>',
            "Templar Assassin": '<tg-emoji emoji-id="6064522215980797912">🟢</tg-emoji>',
            "Viper": '<tg-emoji emoji-id="6061862059266544998">🟢</tg-emoji>',
            "Luna": '<tg-emoji emoji-id="6064138744120741611">🟢</tg-emoji>',
            "Dragon Knight": '<tg-emoji emoji-id="6061964279488188460">🔴</tg-emoji>',
            "Dazzle": '<tg-emoji emoji-id="6062278211532755233">📚</tg-emoji>',
            "Clockwerk": '<tg-emoji emoji-id="6064468047853260553">📚</tg-emoji>',
            "Leshrac": '<tg-emoji emoji-id="6064245985159155473">🔵</tg-emoji>',
            "Nature's Prophet": '<tg-emoji emoji-id="6064634018274485796">🔵</tg-emoji>',
            "Lifestealer": '<tg-emoji emoji-id="6062018963011801353">🔴</tg-emoji>',
            "Dark Seer": '<tg-emoji emoji-id="6062398247278744408">📚</tg-emoji>',
            "Clinkz": '<tg-emoji emoji-id="6064101545408991778">🟢</tg-emoji>',
            "Omniknight": '<tg-emoji emoji-id="6061980239586660582">🔴</tg-emoji>',
            "Enchantress": '<tg-emoji emoji-id="6061974132143166052">🔵</tg-emoji>',
            "Huskar": '<tg-emoji emoji-id="6062174595446739362">🔴</tg-emoji>',
            "Night Stalker": '<tg-emoji emoji-id="6061937216899256550">🔴</tg-emoji>',
            "Broodmother": '<tg-emoji emoji-id="6062384902815354947">📚</tg-emoji>',
            "Bounty Hunter": '<tg-emoji emoji-id="6064255494216748369">🟢</tg-emoji>',
            "Weaver": '<tg-emoji emoji-id="6062351603933909860">🟢</tg-emoji>',
            "Jakiro": '<tg-emoji emoji-id="6062211179978166339">🔵</tg-emoji>',
            "Batrider": '<tg-emoji emoji-id="6064421267069472479">📚</tg-emoji>',
            "Chen": '<tg-emoji emoji-id="6064294763102736140">📚</tg-emoji>',
            "Spectre": '<tg-emoji emoji-id="6061877302105477141">🟢</tg-emoji>',
            "Doom": '<tg-emoji emoji-id="6062238092243243286">🔴</tg-emoji>',
            "Ancient Apparition": '<tg-emoji emoji-id="6062298535318000351">🔵</tg-emoji>',
            "Ursa": '<tg-emoji emoji-id="6061953550659883060">🟢</tg-emoji>',
            "Spirit Breaker": '<tg-emoji emoji-id="6062212988159398402">🔴</tg-emoji>',
            "Gyrocopter": '<tg-emoji emoji-id="6062215659629061561">🟢</tg-emoji>',
            "Alchemist": '<tg-emoji emoji-id="6061874604866015790">🔴</tg-emoji>',
            "Silencer": '<tg-emoji emoji-id="6062244603413664044">🔵</tg-emoji>',
            "Outworld Destroyer": '<tg-emoji emoji-id="6064612483308457397">🔵</tg-emoji>',
            "Lycan": '<tg-emoji emoji-id="6064375495602999258">📚</tg-emoji>',
            "Brewmaster": '<tg-emoji emoji-id="6061862883900264920">📚</tg-emoji>',
            "Shadow Demon": '<tg-emoji emoji-id="6062334733302370465">🔵</tg-emoji>',
            "Lone Druid": '<tg-emoji emoji-id="6064222487393078839">📚</tg-emoji>',
            "Chaos Knight": '<tg-emoji emoji-id="6062017154830570512">🔴</tg-emoji>',
            "Meepo": '<tg-emoji emoji-id="6062221629633599535">🟢</tg-emoji>',
            "Treant Protector": '<tg-emoji emoji-id="6062215127053111729">🔴</tg-emoji>',
            "Ogre Magi": '<tg-emoji emoji-id="6061878204048609835">🔴</tg-emoji>',
            "Undying": '<tg-emoji emoji-id="6064609433881678147">🔴</tg-emoji>',
            "Rubick": '<tg-emoji emoji-id="6062239977733886601">🔵</tg-emoji>',
            "Disruptor": '<tg-emoji emoji-id="6064448153564745401">🔵</tg-emoji>',
            "Nyx Assassin": '<tg-emoji emoji-id="6061919702022622872">📚</tg-emoji>',
            "Naga Siren": '<tg-emoji emoji-id="6061868110875463788">🟢</tg-emoji>',
            "Keeper of the Light": '<tg-emoji emoji-id="6064394346214461058">🔵</tg-emoji>',
            "Io": '<tg-emoji emoji-id="6062230820863611549">📚</tg-emoji>',
            "Visage": '<tg-emoji emoji-id="6062254202665569743">📚</tg-emoji>',
            "Slark": '<tg-emoji emoji-id="6062168303319650843">🟢</tg-emoji>',
            "Medusa": '<tg-emoji emoji-id="6062362427251495358">🟢</tg-emoji>',
            "Troll Warlord": '<tg-emoji emoji-id="6064360695145697016">🟢</tg-emoji>',
            "Centaur Warrunner": '<tg-emoji emoji-id="6062097041222274851">🔴</tg-emoji>',
            "Magnus": '<tg-emoji emoji-id="6064496922918391606">📚</tg-emoji>',
            "Timbersaw": '<tg-emoji emoji-id="6064568103411388841">🔴</tg-emoji>',
            "Bristleback": '<tg-emoji emoji-id="6061862102216217916">🔴</tg-emoji>',
            "Tusk": '<tg-emoji emoji-id="6062111506672128077">🔴</tg-emoji>',
            "Skywrath Mage": '<tg-emoji emoji-id="6064350679281962923">🔵</tg-emoji>',
            "Abaddon": '<tg-emoji emoji-id="6064623817727152506">📚</tg-emoji>',
            "Elder Titan": '<tg-emoji emoji-id="6062004720900247816">🔴</tg-emoji>',
            "Legion Commander": '<tg-emoji emoji-id="6062003041568037236">🔴</tg-emoji>',
            "Techies": '<tg-emoji emoji-id="6064194488501276422">📚</tg-emoji>',
            "Ember Spirit": '<tg-emoji emoji-id="6062314413812098321">🟢</tg-emoji>',
            "Earth Spirit": '<tg-emoji emoji-id="6061952988019167874">🔴</tg-emoji>',
            "Underlord": '<tg-emoji emoji-id="6062200060307836531">🔴</tg-emoji>',
            "Terrorblade": '<tg-emoji emoji-id="6064443330316472109">🟢</tg-emoji>',
            "Phoenix": '<tg-emoji emoji-id="6062297770813821507">📚</tg-emoji>',
            "Oracle": '<tg-emoji emoji-id="6062071215583924862">🔵</tg-emoji>',
            "Winter Wyvern": '<tg-emoji emoji-id="6062264639436100075">📚</tg-emoji>',
            "Arc Warden": '<tg-emoji emoji-id="6062221122827456836">🟢</tg-emoji>',
            "Monkey King": '<tg-emoji emoji-id="6062069394517791133">🟢</tg-emoji>',
            "Dark Willow": '<tg-emoji emoji-id="6064600805292379746">📚</tg-emoji>',
            "Pangolier": '<tg-emoji emoji-id="6061906576602568469">📚</tg-emoji>',
            "Grimstroke": '<tg-emoji emoji-id="6061874050815234471">🔵</tg-emoji>',
            "Hoodwink": '<tg-emoji emoji-id="6062098656129979353">🟢</tg-emoji>',
            "Void Spirit": '<tg-emoji emoji-id="6064163289858838043">📚</tg-emoji>',
            "Snapfire": '<tg-emoji emoji-id="6062098398431940095">📚</tg-emoji>',
            "Mars": '<tg-emoji emoji-id="6062056565450477147">🔴</tg-emoji>',
            "Dawnbreaker": '<tg-emoji emoji-id="6062338388319540368">🔴</tg-emoji>',
            "Marci": '<tg-emoji emoji-id="6062225477924295349">📚</tg-emoji>',
            "Primal Beast": '<tg-emoji emoji-id="6062167156563384847">🔴</tg-emoji>',
            "Muerta": '<tg-emoji emoji-id="6061974394136171083">🔵</tg-emoji>',
            "Largo": '<tg-emoji emoji-id="6269259626194150042">🐸</tg-emoji>',
            "Kez": '<tg-emoji emoji-id="5442844181129104405">🤩</tg-emoji>',
            "Ringmaster": '<tg-emoji emoji-id="6269209104493845341">🤡</tg-emoji>',
            "Bex & Bogg": '<tg-emoji emoji-id="5249071989926175994">⭐</tg-emoji>'
        }

        self.item_emojis_norm = {self._norm_item_name(k): v for k, v in self.item_emojis.items()}
        self._load_heroes()
        self._load_items()

    def _norm_item_name(self, name: str) -> str:
        if not name:
            return ""
        name = name.lower().replace("’", "'")
        name = name.replace("'", "")
        name = name.replace("-", " ")
        name = " ".join(name.split())
        return name

    def _to_account_id(self, raw_id: int) -> int:
        return raw_id - 76561197960265728 if raw_id > 76561197960265728 else raw_id

    async def close_msg(self, call):
        try:
            await call.delete()
        except Exception as e:
            await call.answer(f"Не получилось удалить сообщение 😡\n{e}", alert=True)

    def _load_heroes(self):
        try:
            resp = requests.get(f"{API_URL}/heroes")
            data = resp.json()
            self.heroes = {h["id"]: h["localized_name"] for h in data}
        except Exception as e:
            print(f"[DotaStats] Ошибка загрузки героев: {e}")
            self.heroes = {}

    def _load_items(self):
        try:
            resp = requests.get(f"{API_URL}/constants/items")
            data = resp.json()
            self.items = {v["id"]: k.replace("_", " ").title() for k, v in data.items() if "id" in v}
        except Exception as e:
            print(f"[DotaStats] Ошибка загрузки предметов: {e}")
            self.items = {}

    # ---------- режим игры (ранговая / не ранговая) ----------
    GAME_MODES = {
        1: "All Pick", 2: "Captains Mode", 3: "Random Draft", 4: "Single Draft",
        5: "All Random", 8: "Reverse Captains Mode", 11: "Mid Only", 12: "Least Played",
        13: "Limited Heroes", 16: "Captains Draft", 17: "Balanced Draft", 18: "Ability Draft",
        20: "All Random Deathmatch", 21: "1v1 Mid", 22: "All Pick", 23: "Turbo",
        24: "Mutation", 25: "Coaches Challenge",
    }
    LOBBY_TYPES = {
        0: "Не ранговая", 1: "Тренировка", 2: "Турнир", 3: "Обучение", 4: "Против ботов",
        8: "1v1 Мид", 9: "Battle Cup",
    }
    RANKED_LOBBIES = (5, 6, 7)  # 7 - ранговый подбор, 5/6 - старые рейтинговые лобби
    RANKED_ICON = '<tg-emoji emoji-id="5456498809875995940">🏆</tg-emoji>'

    def _format_game_mode(self, game_mode, lobby_type):
        """'🏆 Ранговая · All Pick' / 'Не ранговая · Turbo'. None, если OpenDota не отдал данные."""
        if game_mode is None and lobby_type is None:
            return None

        parts = []
        if lobby_type in self.RANKED_LOBBIES:
            parts.append(f"{self.RANKED_ICON} Ранговая")
        elif lobby_type is not None:
            parts.append(self.LOBBY_TYPES.get(lobby_type, "Не ранговая"))

        if game_mode:
            parts.append(self.GAME_MODES.get(game_mode, f"Режим #{game_mode}"))

        return " · ".join(parts) if parts else None

    def _format_match_time(self, start_time: int) -> str:
        try:
            tz_offset = int(self.config["TIMEZONE"])
            match_time = datetime.fromtimestamp(start_time, tz=timezone.utc) + timedelta(hours=tz_offset)
            now = datetime.now(timezone.utc) + timedelta(hours=tz_offset)
            time_diff = now - match_time

            seconds = int(time_diff.total_seconds())

            if seconds < 60:
                return f"только что ({match_time.strftime('%d.%m.%Y %H:%M')})"
            elif seconds < 3600:
                minutes = seconds // 60
                return f"{minutes} минут назад ({match_time.strftime('%d.%m.%Y %H:%M')})"
            elif seconds < 86400:
                hours = seconds // 3600
                return f"{hours} часов назад ({match_time.strftime('%d.%m.%Y %H:%M')})"
            else:
                days = seconds // 86400
                return f"{days} дней назад ({match_time.strftime('%d.%m.%Y %H:%M')})"
        except Exception as e:
            print(f"[DotaStats] Ошибка форматирования времени: {e}")
            return "неизвестно"

    def _format_rank(self, rank_code):
        if not rank_code:
            return None
        rank_names = {
            1: "Herald", 2: "Guardian", 3: "Crusader", 4: "Archon",
            5: "Legend", 6: "Ancient", 7: "Divine", 8: "Immortal",
        }
        major = rank_code // 10
        minor = rank_code % 10
        name = rank_names.get(major)
        if not name:
            return None
        icon = self.rank_emojis.get(name, "")
        if major < 8:
            return f"{name} {minor} {icon}"
        return f"{name} {icon}"

    @loader.command(
        en_doc="- show your profile (uses PLAYER_ID)",
        ru_doc="- показать свой профиль (использует PLAYER_ID)",
        ua_doc="- показати свій профіль (використовує PLAYER_ID)",
    )
    async def profile2cmd(self, message: Message):
        pid = self.config["PLAYER_ID"]
        if not pid:
            return await self._rich(message, self._rich_note("Не задан Steam ID"))
        await self._send_profile(message, pid)

    @loader.command(
        en_doc="- show profile by Steam account_id",
        ru_doc="- показать профиль по Steam account_id",
        ua_doc="- показати профіль за Steam account_id",
    )
    async def profileidcmd(self, message: Message):
        args = utils.get_args_raw(message)
        if not args or not args.isdigit():
            return await self._rich(message, "<p>Используй: <code>.profileid &lt;id&gt;</code></p>")
        await self._send_profile(message, args)

    @loader.command(
        en_doc="- check OpenDota site and API availability",
        ru_doc="- проверить доступность сайта и API OpenDota",
        ua_doc="- перевірити доступність сайту та API OpenDota",
    )
    async def odcheckcmd(self, message: Message):
        checks = [
            ("Сайт", await self._check_endpoint_async("https://www.opendota.com")),
            ("API", await self._check_endpoint_async(f"{API_URL}/heroes")),
        ]

        pid = self.config["PLAYER_ID"]
        if pid:
            checks.append(
                (
                    "Матчи игрока",
                    await self._check_endpoint_async(
                        f"{API_URL}/players/{pid}/matches",
                        params={"limit": 1},
                    ),
                )
            )

        rows = []
        for label, result in checks:
            icon = "<tg-emoji emoji-id=5429381339851796035>✅</tg-emoji>" if result["ok"] else "<tg-emoji emoji-id=5210952531676504517>❌</tg-emoji>"
            error = escape(str(result.get("error", ""))) if not result["ok"] else ""
            rows.append(
                "<tr>"
                f"<td>{icon} {escape(label)}</td>"
                f"<td align=\"center\"><code>{escape(str(result['status']))}</code></td>"
                f"<td align=\"right\"><code>{result['elapsed']}s</code></td>"
                f"<td>{error}</td>"
                "</tr>"
            )

        html = (
            "<h2><tg-emoji emoji-id=5285533062518566401>🔎</tg-emoji>Проверка OpenDota<tg-emoji emoji-id=5319066603797635666>🦞</tg-emoji></h2>"
            "<table bordered striped compact>"
            "<tr><th>Что</th><th>Статус</th><th>Время</th><th>Ошибка</th></tr>"
            + "".join(rows) +
            "</table>"
        )

        if not pid:
            html += self._rich_note("PLAYER_ID не задан, проверка матчей игрока пропущена")

        html += self._btn_row(
            self._url_btn("<tg-emoji emoji-id=5399904034406561469>🌐</tg-emoji> Сайт OpenDota", "https://www.opendota.com", "primary"),
            self._url_btn("<tg-emoji emoji-id=5445275347366989283>📚</tg-emoji> Документация API", "https://docs.opendota.com", "success"),
        )
        if pid:
            html += self._btn_row(
                self._url_btn("<tg-emoji emoji-id=5818715087237549366>👤</tg-emoji> Мой профиль", self._player_opendota_url(self._acc(pid))),
            )

        legacy_lines = ["<b>Проверка OpenDota</b>\n"]
        for label, result in checks:
            if result["ok"]:
                legacy_lines.append(
                    f"✅ {label}: <code>{result['status']}</code> за <code>{result['elapsed']}s</code>"
                )
            else:
                error = escape(str(result.get("error", "неизвестная ошибка")))
                legacy_lines.append(
                    f"❌ {label}: <code>{result['status']}</code> за <code>{result['elapsed']}s</code> | {error}"
                )
        if not pid:
            legacy_lines.append('\n<tg-emoji emoji-id="5390972675684337321">🤐</tg-emoji> PLAYER_ID не задан, проверка матчей игрока пропущена')

        await self._rich(message, html, "\n".join(legacy_lines))

    STEAM64_BASE = 76561197960265728

    _MONTHS_RU = {
        "jan": "января", "feb": "февраля", "mar": "марта", "apr": "апреля",
        "may": "мая", "jun": "июня", "jul": "июля", "aug": "августа",
        "sep": "сентября", "oct": "октября", "nov": "ноября", "dec": "декабря",
    }

    def _pretty_steam_date(self, raw: str) -> str:
        """'7 Sep, 2024 @ 1:57pm' -> '7 сентября 2024 · 13:57'."""
        m = re.fullmatch(r"\s*(\d{1,2})\s+(\w{3})\w*,?\s+(\d{4})\s*@\s*(\d{1,2}):(\d{2})\s*([ap]m)\s*", raw, flags=re.I)
        if m:
            day, mon, year, hour, minute, ampm = m.groups()
            month = self._MONTHS_RU.get(mon.lower())
            if month:
                h = int(hour) % 12 + (12 if ampm.lower() == "pm" else 0)
                return f"{int(day)} {month} {year} · {h:02d}:{minute}"
        return raw.replace(" @ ", " · ").replace("@", "·")

    def _fetch_aliases(self, steam64: int):
        """Неофициальный эндпоинт Steam Community: прошлые ники, новые сверху."""
        resp = requests.get(
            f"https://steamcommunity.com/profiles/{steam64}/ajaxaliases/",
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=8,
        )
        resp.raise_for_status()
        data = resp.json()
        return data if isinstance(data, list) else []

    async def _get_nick_history(self, pid, current_name: str, limit: int = 5):
        """Прошлые ники: ([(ник, дата)] не больше limit, всего прошлых ников). При ошибке — ([], 0)."""
        try:
            steam64 = int(self._acc(pid)) + self.STEAM64_BASE
            data = await asyncio.to_thread(self._fetch_aliases, steam64)
        except Exception:
            return [], 0

        history, seen = [], set()
        for entry in data:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("newname", "")).strip()
            if not name or name == current_name or name == str(steam64) or name in seen:
                continue
            seen.add(name)
            if len(history) < limit:
                history.append((name, self._pretty_steam_date(str(entry.get("timechanged", "")).strip())))
        return history, len(seen)

    def _nick_history_html(self, current_name: str, history, total: int) -> str:
        rows = (
            f'<tr><td align="center"><tg-emoji emoji-id="5429381339851796035">✅</tg-emoji> <b>{escape(current_name)}</b></td>'
            f'<td align="center"><tg-emoji emoji-id="5979054952360711289">✔️</tg-emoji> <b>сейчас</b></td></tr>'
        )
        for name, when in history:
            rows += (
                f'<tr><td align="center"><tg-emoji emoji-id="6114060708075277880">✅</tg-emoji> {escape(name)}</td>'
                f'<td align="center"><tg-emoji emoji-id="5402336377465500574">🗓</tg-emoji> <i>{escape(when)}<tg-emoji emoji-id="5316575093269214796">⏰</tg-emoji></i></td></tr>'
            )
        shown = len(history)
        footer = f"<tg-emoji emoji-id=5188463524568926712>⚠️</tg-emoji> Показаны последние {shown} из {total} <tg-emoji emoji-id=5188463524568926712>⚠️</tg-emoji>" if total > shown else f"Всего прошлых ников: {total}"
        return (
            f'<p><b><tg-emoji emoji-id="5267470401461564700">✍️</tg-emoji> История ников</b></p>'
            "<table bordered striped compact>"
            f'<tr><th align="center"><tg-emoji emoji-id="5422683699130933153">🪪</tg-emoji> Ник</th>'
            f'<th align="center"><tg-emoji emoji-id="5237814653010076467">🗓</tg-emoji> Когда сменил</th></tr>'
            + rows +
            "</table>"
            f"<p><sub>{footer}</sub></p>"
            "<cite>Steam Community</cite>"
        )

    async def _send_profile(self, message: Message, pid: str):
        try:
            r = await self._get_json_async(f"/players/{pid}")
            profile = r.get("profile", {})

            wl = await self._get_json_async(f"/players/{pid}/wl")
            win, lose = wl.get("win", 0), wl.get("lose", 0)
            total = win + lose
            wr = round(win / total * 100, 2) if total > 0 else 0

            rank_tier = r.get("rank_tier")
            leaderboard_rank = r.get("leaderboard_rank")
            rank_names = {
                1: "Herald", 2: "Guardian", 3: "Crusader", 4: "Archon",
                5: "Legend", 6: "Ancient", 7: "Divine", 8: "Immortal",
            }

            rank_info = "Неизвестно"
            rank_icon = ""
            if rank_tier:
                major = rank_tier // 10
                minor = rank_tier % 10
                rank_name = rank_names.get(major, "Неизвестно")
                rank_icon = self.rank_emojis.get(rank_name, "")
                if major < 8:
                    rank_info = f"{rank_name} {minor} {rank_icon}"
                else:
                    if leaderboard_rank:
                        rank_info = f"{rank_name} (Топ {leaderboard_rank}) {rank_icon}"
                    else:
                        rank_info = f"{rank_name} {rank_icon}"

            raw_name = str(profile.get("personaname", "Unknown"))
            persona = escape(raw_name)
            wr_icon = "🟢" if wr >= 55 else "🟡" if wr >= 50 else "🔴"

            avatar_html = ""
            avatar_url = str(profile.get("avatarfull") or profile.get("avatarmedium") or "")
            if avatar_url.startswith(("http://", "https://")):
                avatar_html = (
                    "<blockquote>"
                    f'<img src="{escape(avatar_url, quote=True)}"/>'
                    "</blockquote>"
                )
            history_inner = ""
            if self._rich_enabled():
                history, total = await self._get_nick_history(pid, raw_name)
                if history:
                    history_inner = self._nick_history_html(raw_name, history, total)
            history_html = f"<blockquote>{history_inner}</blockquote>" if history_inner else ""

            html = (
                avatar_html
                + f'<h2><tg-emoji emoji-id="5235611059909323996">⭐️</tg-emoji> {persona}</h2>'
                "<table bordered compact>"
                f'<tr><td><tg-emoji emoji-id="5422683699130933153">🪪</tg-emoji> Steam ID</td><td><code>{escape(str(pid))}</code></td></tr>'
                f'<tr><td><tg-emoji emoji-id="5456498809875995940">🏆</tg-emoji> Ранг</td><td>{rank_info}</td></tr>'
                f'<tr><td><tg-emoji emoji-id="5429381339851796035">✅</tg-emoji> Победы</td><td><b>{win}</b></td></tr>'
                f'<tr><td><tg-emoji emoji-id="5465225015190367274">👎</tg-emoji> Поражения</td><td><b>{lose}</b></td></tr>'
                f'<tr><td><tg-emoji emoji-id="5364265190353286344">📊</tg-emoji> Винрейт</td><td>{wr_icon} <b>{wr}%</b></td></tr>'
                "</table>"
                + history_html
                + self._btn_row(
                    self._url_btn("<tg-emoji emoji-id=5231200819986047254>📊</tg-emoji> OpenDota", self._player_opendota_url(self._acc(pid)), "primary"),
                    self._url_btn("<tg-emoji emoji-id=5233425260858066110>📈</tg-emoji> Dotabuff", f"https://www.dotabuff.com/players/{self._acc(pid)}", "success"),
                )
                + self._btn_row(
                    self._copy_btn("<tg-emoji emoji-id=5408946052961170713>📋</tg-emoji> Скопировать Steam ID", str(pid)),
                )
            )
            legacy = (
                f'<blockquote><tg-emoji emoji-id="5235611059909323996">⭐️</tg-emoji> Профиль: <code>{persona}</code></blockquote>\n'
                f'<blockquote><tg-emoji emoji-id="5422683699130933153">🪪</tg-emoji> Steam ID: <code>{escape(str(pid))}</code></blockquote>\n'
                f'<blockquote><tg-emoji emoji-id="5456498809875995940">🏆</tg-emoji> Ранг: {rank_info}</blockquote>\n'
                f'<blockquote><tg-emoji emoji-id="5429381339851796035">✅</tg-emoji> Победы: {win}</blockquote>\n'
                f'<blockquote><tg-emoji emoji-id="5465225015190367274">👎</tg-emoji> Поражения: {lose}</blockquote>\n'
                f'<blockquote><tg-emoji emoji-id="5364265190353286344">📊</tg-emoji> Винрейт: {wr}%</blockquote>\n'
            )
            try:
                await self._rich(message, html, legacy)
            except Exception:
                if not history_inner:
                    raise
                await self._rich(message, html.replace(history_html, history_inner), legacy)
        except Exception as e:
            await self._rich(message, self._rich_note(f"Ошибка загрузки профиля: {escape(str(e))}"))

    @loader.command(
        en_doc="- last 200 matches for PLAYER_ID",
        ru_doc="- последние 200 матчей по PLAYER_ID",
        ua_doc="- останні 200 матчів для PLAYER_ID",
    )
    async def dota2cmd(self, message: Message):
        pid = self.config["PLAYER_ID"]
        if not pid:
            return await utils.answer(message, '<tg-emoji emoji-id="5390972675684337321">🤐</tg-emoji> Не задан Steam ID')

        try:
            matches = await self._fetch_player_matches_async(pid, limit=200)
            if not matches:
                return await utils.answer(message, '<tg-emoji emoji-id="5390972675684337321">🤐</tg-emoji> Нет данных матчей')

            pages = self._build_pages(matches)

            msg = await utils.answer(
                message,
                pages[0]["text"],
                reply_markup=self._pagination_markup(
                    0,
                    len(pages),
                    pid,
                    pages[0]["match_ids"],
                )
            )

            msg_id = str(msg.inline_message_id)
            self._pages_cache[msg_id] = {
                "pages": pages,
                "player_id": str(pid),
            }

        except Exception as e:
            return await utils.answer(message, f"Ошибка: {e}")

    @loader.command(
        en_doc="- last 200 matches (Steam64 or account_id)",
        ru_doc="- последние 200 матчей (Steam64 или account_id)",
        ua_doc="- останні 200 матчів (Steam64 або account_id)",
    )
    async def dota2idcmd(self, message: Message):
        args = utils.get_args_raw(message)
        if not args or not args.isdigit():
            return await utils.answer(
                message,
                '<tg-emoji emoji-id="5390972675684337321">🤐</tg-emoji> Используй: .dota2id <steam_id>'
            )

        raw_id = int(args)

        if raw_id > 76561197960265728:
            pid = raw_id - 76561197960265728
        else:
            pid = raw_id

        try:
            matches = await self._fetch_player_matches_async(pid, limit=200)
            if not matches:
                return await utils.answer(
                    message,
                    '<tg-emoji emoji-id="5390972675684337321">🤐</tg-emoji> Нет данных матчей (профиль скрыт или нет игр)'
                )

            pages = self._build_pages(matches)

            msg = await utils.answer(
                message,
                pages[0]["text"],
                reply_markup=self._pagination_markup(
                    0,
                    len(pages),
                    pid,
                    pages[0]["match_ids"],
                )
            )

            msg_id = str(msg.inline_message_id)
            self._pages_cache[msg_id] = {
                "pages": pages,
                "player_id": str(pid),
            }

        except Exception as e:
            return await utils.answer(message, f"Ошибка: {e}")

    @loader.command(
        en_doc="- match details by match_id",
        ru_doc="- подробности матча по match_id",
        ua_doc="- деталі матчу за match_id",
    )
    async def matchcmd(self, message: Message):
        args = utils.get_args_raw(message)
        if not args or not args.isdigit():
            return await self._rich(message, "<p>Используй: <code>.match id</code></p>")
        await self._send_match_info(message, args)

    async def _send_match_info(self, message: Message, match_id: str):
        try:
            r = await asyncio.to_thread(self._get_match_data, match_id)
            await self._reply(
                message,
                lambda: self._format_match_text(r, str(match_id)),
                lambda: self._format_match_text_legacy(r, str(match_id)),
            )
        except Exception as e:
            await self._rich(message, self._rich_note(f"Ошибка загрузки матча: {escape(str(e))}"))

    def _hero_legacy(self, icon, name, period, games, wins, losses, wr, wr_color, kda, kda_label) -> str:
        return (
            f"─────── ✦ ───────\n"
            f"<b>Герой: {icon} <code>{escape(str(name))}</code></b>\n\n"
            f"─────── ✦ ───────\n\n"
            f'<b>〚<tg-emoji emoji-id="5231200819986047254">📊</tg-emoji>〛 {period}:</b>\n'
            f'〚<tg-emoji emoji-id="5375437280758496345">🎮</tg-emoji>〛 Матчей➛ <b>{games}</b>\n'
            f'〚<tg-emoji emoji-id="5429381339851796035">✅</tg-emoji>〛 Побед➛ <b>{wins}</b>\n'
            f'〚<tg-emoji emoji-id="5352703271536454445">❌</tg-emoji>〛 Поражений➛ <b>{losses}</b>\n'
            f'〚<tg-emoji emoji-id="5244837092042750681">📈</tg-emoji>〛 Винрейт➛ {wr_color} <b>{wr}%</b>\n'
            f'<b>〚<tg-emoji emoji-id="5240271820979981346">⚔️</tg-emoji>〛 {kda_label}</b>\n'
            f"{kda}"
        )

    def _hero_buttons(self, account_id, hero_name) -> str:
        acc = self._acc(account_id)
        return (
            self._btn_row(
                self._url_btn('<tg-emoji emoji-id="5296358707976740392">🦸‍♂</tg-emoji> Все герои', f"https://www.opendota.com/players/{acc}/heroes", "primary"),
                self._url_btn('<tg-emoji emoji-id="5818715087237549366">👤</tg-emoji> Профиль', self._player_opendota_url(acc), "success"),
            )
            + self._btn_row(self._copy_btn('<tg-emoji emoji-id="5408946052961170713">📋</tg-emoji> Скопировать имя героя', str(hero_name)))
            + self.CLOSE_MARK
        )

    CLOSE_MARK = "<!--OPENDOTA_CLOSE-->"
    CLOSE_DATA = "opendota_close"

    def _close_btn(self, key: str = None) -> str:
        data = f"{self.CLOSE_DATA}:{key}" if key else self.CLOSE_DATA
        return self._tg_btn("<tg-emoji emoji-id=5210952531676504517>❌</tg-emoji> Закрыть", "callback_data", "danger", data=data)

    _TOKEN_RE = re.compile(r"^\d{6,}:[A-Za-z0-9_-]{30,}$")

    def _get_bot_token(self, report: list = None):
        """Ищет токен inline-бота разными способами (зависит от лоадера). report — для диагностики."""
        def note(x):
            if report is not None:
                report.append(x)

        inline = getattr(self, "inline", None)
        note(f"self.inline: {type(inline).__name__ if inline is not None else 'нет'}")

        cands = []
        if inline is not None:
            for name in ("bot", "_bot"):
                bot = getattr(inline, name, None)
                note(f"inline.{name}: {type(bot).__name__ if bot is not None else 'нет'}")
                tok = getattr(bot, "token", None)
                if tok:
                    cands.append((f"inline.{name}.token", tok))
            for name in ("bot_token", "_token", "token"):
                tok = getattr(inline, name, None)
                if tok:
                    cands.append((f"inline.{name}", tok))
            try:
                for k, v in vars(inline).items():
                    if isinstance(v, str) and self._TOKEN_RE.match(v):
                        cands.append((f"inline.{k}", v))
            except Exception:
                pass

        db = getattr(self, "_db", None) or getattr(self, "db", None)
        if db is not None:
            for mod in ("hikka.inline", "heroku.inline", "geektg.inline", "inline"):
                try:
                    tok = db.get(mod, "bot_token", None)
                except Exception:
                    tok = None
                if tok:
                    cands.append((f"db[{mod}].bot_token", tok))

        for src, tok in cands:
            if isinstance(tok, str) and self._TOKEN_RE.match(tok):
                note(f"токен найден: {src}")
                return tok
        note("токен не найден")
        return None

    async def _bot_api(self, token: str, method: str, payload: dict) -> dict:
        try:
            resp = await asyncio.to_thread(
                requests.post,
                f"https://api.telegram.org/bot{token}/{method}",
                json=payload,
                timeout=20,
            )
            return resp.json()
        except Exception as e:
            return {"ok": False, "description": f"{type(e).__name__}: {e}"}

    async def _bot_username(self, token: str):
        cached = self.__dict__.get("_bot_uname")
        if cached:
            return cached
        name = getattr(getattr(self, "inline", None), "bot_username", None)
        if not name:
            data = await self._bot_api(token, "getMe", {})
            name = (data.get("result") or {}).get("username")
        if name:
            self._bot_uname = name
        return name


    def _close_map(self) -> dict:
        m = self.__dict__.get("_close_map_cache")
        if m is None:
            try:
                m = dict(self.get("close_map", {}) or {})
            except Exception:
                m = {}
            self._close_map_cache = m
        return m

    def _close_map_put(self, key, chat_id, msg_id):
        m = self._close_map()
        m[str(key)] = [chat_id, msg_id]
        while len(m) > 300:
            m.pop(next(iter(m)))
        try:
            self.set("close_map", m)
        except Exception:
            pass

    async def _send_rich_via_inline(self, message, html: str, delete_original: bool = True):
        """Отправляет rich-сообщение через inline-бота (как inline-формы): работает в любом чате,
        а callback-кнопка «Закрыть» разрешена. Возвращает (сообщение, None) или (None, текст ошибки)."""
        key = None
        try:
            chat_id = getattr(message, "chat_id", None)
            fails = self.__dict__.setdefault("_inline_rich_fail", {})
            if time.time() - fails.get(chat_id, 0) < 600:
                return None, self.__dict__.get("_last_inline_error", "недавно уже не получилось")

            token = self._get_bot_token()
            if not token:
                return None, "не найден токен inline-бота"
            uname = await self._bot_username(token)
            if not uname:
                return None, "не удалось узнать юзернейм бота"

            key = "".join(__import__("random").choices("abcdefghijklmnopqrstuvwxyz0123456789", k=10))
            html = html.replace(self.CLOSE_MARK, self._btn_row(self._close_btn(key)))
            self.__dict__.setdefault("_rich_pending", {})[key] = html

            results = await self._client.inline_query(uname, f"{self.INLINE_CMD} {key}", entity=chat_id)
            if not results:
                raise RuntimeError(self.__dict__.get("_last_inline_error") or "бот не ответил на inline-запрос")

            reply_to = None
            reply = getattr(message, "reply_to", None)
            if reply is not None and getattr(reply, "forum_topic", False):
                reply_to = getattr(reply, "reply_to_top_id", None) or reply.reply_to_msg_id

            sent = await results[0].click(chat_id, reply_to=reply_to)
            try:
                self._close_map_put(key, chat_id, sent.id)
            except Exception:
                pass
            if delete_original:
                try:
                    await message.delete()
                except Exception:
                    pass
            return sent, None
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
            logger.warning("OpenDota: rich via inline failed: %s", err)
            self._last_inline_error = err
            try:
                self.__dict__.setdefault("_inline_rich_fail", {})[getattr(message, "chat_id", None)] = time.time()
            except Exception:
                pass
            return None, err
        finally:
            if key:
                self.__dict__.get("_rich_pending", {}).pop(key, None)

    INLINE_CMD = "opendota_rich"

    async def client_ready(self, *args, **kwargs):
        """Прячем служебный inline-обработчик из списка команд модуля (.help), но только если он уже
        надёжно зарегистрирован в общем диспетчере — иначе оставляем как есть, чтобы ничего не сломать."""
        try:
            am = getattr(self, "allmodules", None) or getattr(getattr(self, "inline", None), "_allmodules", None)
            global_h = getattr(am, "inline_handlers", None)
            mine_h = getattr(self, "inline_handlers", None)
            if (
                isinstance(global_h, dict)
                and isinstance(mine_h, dict)
                and global_h is not mine_h
                and global_h.get(self.INLINE_CMD) is not None
            ):
                mine_h.pop(self.INLINE_CMD, None)
        except Exception as e:
            logger.info("OpenDota: не удалось скрыть служебный обработчик: %s", e)

    @_inline_handler()
    async def opendota_rich_inline_handler(self, query):
        key = (getattr(query, "args", None) or "").strip()
        html = self.__dict__.get("_rich_pending", {}).get(key)
        if not html:
            return
        qid = getattr(query, "id", None) or getattr(getattr(query, "inline_query", None), "id", None)
        token = self._get_bot_token()
        if not qid or not token:
            return

        async def answer(content_html):
            return await self._bot_api(token, "answerInlineQuery", {
                "inline_query_id": qid,
                "cache_time": 0,
                "is_personal": True,
                "results": [{
                    "type": "article",
                    "id": key,
                    "title": "OpenDota",
                    "input_message_content": {"rich_message": {"html": content_html}},
                }],
            })

        data = await answer(html)
        if not data.get("ok"):
            plain = re.sub(r"<tg-emoji[^>]*>(.*?)</tg-emoji>", r"\1", html, flags=re.S)
            data = await answer(plain)
        if not data.get("ok"):
            self._last_inline_error = data.get("description") or str(data)
            logger.warning("OpenDota: answerInlineQuery failed: %s", self._last_inline_error)
        return None

    async def _delete_checked(self, chat, msg_id) -> bool:
        """Удаляет сообщение юзерботом и проверяет, что оно реально было удалено."""
        res = await self._client.delete_messages(chat, [msg_id])
        items = res if isinstance(res, (list, tuple)) else [res]
        return sum(getattr(r, "pts_count", 0) or 0 for r in items) > 0

    async def _answer_call(self, call, text: str, alert: bool = False):
        for kw in ({"show_alert": alert}, {"alert": alert}):
            try:
                return await call.answer(text, **kw)
            except TypeError:
                continue
            except Exception:
                return

    @_callback_handler()
    async def opendota_close_callback_handler(self, call):
        data = getattr(call, "data", None) or ""
        if data != self.CLOSE_DATA and not data.startswith(self.CLOSE_DATA + ":"):
            return
        key = data.split(":", 1)[1] if ":" in data else None
        logger.info("OpenDota: close pressed")
        user = getattr(call, "from_user", None)
        owners = {
            getattr(self, "tg_id", None),
            getattr(self, "_tg_id", None),
            getattr(self._client, "tg_id", None),
            getattr(self._client, "_tg_id", None),
        }
        try:
            owners.add((await self._client.get_me()).id)
        except Exception:
            pass
        owners.discard(None)
        chat = getattr(getattr(call, "message", None), "chat", None)
        is_private = str(getattr(chat, "type", "")).lower().endswith("private")
        if user and owners and user.id not in owners and not is_private:
            return await self._answer_call(
                call, f"Это не твоё сообщение (нажал {user.id}, владелец {sorted(owners)})", alert=True
            )

        errors = []
        deleted = False

        msg = getattr(call, "message", None)
        if msg is not None:
            try:
                await msg.delete()
                deleted = True
            except Exception as e:
                errors.append(f"bot: {e}")

        if not deleted and key:
            target = self._close_map().get(key)
            if target:
                try:
                    if await self._delete_checked(target[0], target[1]):
                        deleted = True
                    else:
                        errors.append("сообщение уже удалено или не найдено")
                except Exception as e:
                    errors.append(f"{e}")
            else:
                errors.append("нет записи об этом сообщении")

        inline_id = getattr(call, "inline_message_id", None)
        if not deleted and inline_id:
            try:
                from telethon import utils as tl_utils
                mid, peer, _dc = tl_utils.resolve_inline_message_id(inline_id)
                targets = []
                targets.append(peer)
                for t in targets:
                    try:
                        if await self._delete_checked(t, mid):
                            deleted = True
                            break
                    except Exception as e:
                        errors.append(f"{t}: {e}")
            except Exception as e:
                errors.append(f"inline: {e}")

        if not deleted:
            try:
                await call.delete()
                deleted = True
            except Exception as e:
                errors.append(f"call: {e}")

        if not deleted:
            logger.info("OpenDota: close failed: %s", errors)
            return await self._answer_call(call, "Не получилось удалить сообщение 😡\n" + "\n".join(errors)[:150], alert=True)
        await self._answer_call(call, "")

    def _hero_inline_markup(self, account_id):
        """Те же кнопки, но обычные inline — для режима без rich."""
        acc = self._acc(account_id)
        return [
            [
                self._btn("🦸‍♂ Все герои", style="primary", url=f"https://www.opendota.com/players/{acc}/heroes"),
                self._btn("👤 Профиль", style="success", url=self._player_opendota_url(acc)),
            ],
            [self._btn("❌ Закрыть", style="danger", action="close")],
        ]

    def _hero_html(self, icon, name, period, games, wins, losses, wr, wr_color, kda, kda_label, buttons=""):
        return (
            f"<h2>{icon} {escape(str(name))}</h2>"
            f'<h3><tg-emoji emoji-id="5231200819986047254">📊</tg-emoji> {period}</h3>'
            "<table bordered compact>"
            f'<tr><td><tg-emoji emoji-id="5375437280758496345">🎮</tg-emoji> Матчей</td><td><b>{games}</b></td></tr>'
            f'<tr><td><tg-emoji emoji-id="5429381339851796035">✅</tg-emoji> Побед</td><td><b>{wins}</b></td></tr>'
            f'<tr><td><tg-emoji emoji-id="5352703271536454445">❌</tg-emoji> Поражений</td><td><b>{losses}</b></td></tr>'
            f'<tr><td><tg-emoji emoji-id="5244837092042750681">📈</tg-emoji> Винрейт</td><td>{wr_color} <b>{wr}%</b></td></tr>'
            f'<tr><td><tg-emoji emoji-id="5240271820979981346">⚔️</tg-emoji> {kda_label}</td><td><code>{kda}</code></td></tr>'
            "</table>"
            + buttons
        )

    _HERO_ALIASES = {
        "Anti-Mage": ["am", "antimage", "anti mage", "магина", "ам", "антимаг", "анти маг", "анти-маг"],
        "Axe": ["топор", "акс", "axe", "акс ту акс", "акстуакс"],
        "Juggernaut": ["джагер", "джаггер", "джаггернаут", "джаг", "юрнеро"],
        "Pudge": ["пудж", "пудже", "мясник", "butcher", "бутчер"],
        "Invoker": ["инвокер", "инвок", "карл", "carl"],
        "Bane": ["бейн", "бэйн"],
        "Bloodseeker": ["bs", "seeker", "blood", "бс", "бладсикер", "блудсикер", "кровавый", "сикер"],
        "Crystal Maiden": ["cm", "crystal", "rylai", "цм", "кристалка", "кристал", "кристал мейден", "кристал мэйден", "рилай"],
        "Drow Ranger": ["drow", "traxex", "дровка", "дроу", "дров", "дроу рейнджер", "траксес", "траксэс"],
        "Earthshaker": ["es", "shaker", "earth shaker", "ес", "шейкер", "ершейкер", "ертшейкер", "старый бог", "тотем", "бревно"],
        "Mirana": ["potma", "мирана", "мира", "принцесса", "потма"],
        "Morphling": ["morph", "морф", "морфа", "морфлинг", "морфлинга"],
        "Shadow Fiend": ["sf", "nevermore", "shadowfiend", "сф", "шадоу фиенд", "шэдоу фиенд", "шадоу финд", "невермор", "шф"],
        "Phantom Lancer": ["pl", "lancer", "phantomlancer", "пл", "ланс", "лансер", "фантом лансер", "фантомлансер"],
        "Puck": ["пак", "пук", "пукичь"],
        "Razor": ["рейзор", "разор", "рэйзор", "бритва"],
        "Sand King": ["sk", "sandking", "ск", "сэнд кинг", "сенд кинг", "сандкинг", "песок", "скорпион"],
        "Storm Spirit": ["storm", "stormspirit", "шторм", "шторм спирит", "штормспирит"],
        "Sven": ["свен", "свена", "скитер"],
        "Tiny": ["тини", "тайни"],
        "Vengeful Spirit": ["vs", "vengeful", "вс", "венга", "венджфул"],
        "Windranger": ["wr", "windrunner", "wind ranger", "wind runner", "вр", "виндрейнджер", "виндранер", "виндранджер", "виндренжер", "виндраннер", "лучница", "виндра"],
        "Zeus": ["зевс", "зус", "зевса"],
        "Kunkka": ["kunka", "admiral", "кунка", "кункка", "рохего", "адмирал"],
        "Lina": ["лина", "лину"],
        "Lion": ["лион", "лайон", "лев", "лиона"],
        "Shadow Shaman": ["shaman", "shadowshaman", "rhasta", "шаман", "шадоу шаман", "шэдоу шаман", "шадоушаман", "шш", "раста"],
        "Slardar": ["слардар", "слардара"],
        "Tidehunter": ["tide", "tidehunter", "тайд", "тайдик", "тайдхантер", "тайд хантер", "тайдхантера", "тайда"],
        "Witch Doctor": ["wd", "witchdoctor", "вд", "витч доктор", "вич доктор", "витчдоктор", "вичдоктор", "колдун", "вич", "сыншлюхи", "сын шлюхи"],
        "Lich": ["лич", "лича"],
        "Riki": ["рики", "рикки", "крыса", "инвизная крыса"],
        "Enigma": ["энигма", "энигму", "катя возьми телефон", "катявозьмителефон", "поня"],
        "Tinker": ["tk", "тинкер", "тинкера", "пидорас"],
        "Sniper": ["снайпер", "снайп", "снайпера", "снайпу"],
        "Necrophos": ["necrolyte", "некрофос", "некр", "некро", "некрик", "некрофил", "некрофоса", "некролит"],
        "Warlock": ["wl", "варлок", "вл", "варлока"],
        "Beastmaster": ["bm", "beast", "бист", "бистмастер", "бм", "бист мастер", "бистмастера"],
        "Queen of Pain": ["qop", "queen", "akasha", "qoP", "квин", "квин оф пейн", "квинофпейн", "акаша"],
        "Venomancer": ["venom", "веном", "веномансер", "веномансера"],
        "Faceless Void": ["fv", "void", "facelessvoid", "фв", "войд", "воид", "фейслес войд", "фейслесс войд", "фейслесвойд", "фейслес", "фейслесс"],
        "Wraith King": ["wk", "wraith", "wraithking", "skeleton king", "skeletonking", "вк", "врейс кинг", "рейс кинг", "врейт кинг", "врейскинг", "скелетон кинг", "скелет", "скелетон", "папичь", "папаня"],
        "Death Prophet": ["dp", "deathprophet", "banshee", "дп", "дэт профет", "дет профет", "дэс профет", "дедпрофет", "банша", "ведьма"],
        "Phantom Assassin": ["pa", "phantomassassin", "mortred", "па", "фантом ассасин", "фантомассасин", "фантом асасин", "фантомка", "мортред"],
        "Pugna": ["пугна", "пугну"],
        "Templar Assassin": ["ta", "templar", "templarassassin", "lanaya", "та", "темплар", "темплар ассасин", "темпларка", "ланая", "темпларассасин"],
        "Viper": ["вайпер", "вайп", "вайпера"],
        "Luna": ["луна", "луну"],
        "Dragon Knight": ["dk", "dragon", "dragonknight", "дк", "дракон", "драгон", "драгон найт", "драгонкнайт", "драконайт"],
        "Dazzle": ["даззл", "дазл", "дазла", "даззла"],
        "Clockwerk": ["cw", "clock", "clockwork", "клок", "клокверк", "клокворк", "клокверка", "часы", "клокв"],
        "Leshrac": ["lesh", "лешрак", "леший", "лешрака"],
        "Nature's Prophet": ["np", "furion", "prophet", "natures prophet", "naturesprophet", "нп", "фурион", "фура", "профет", "нейчерс профет", "нейчер профет", "нэйчерс профет", "фурион по фарму чемпион", "фурионпофармучемпион", "фпфч"],
        "Lifestealer": ["ls", "naix", "life stealer", "лс", "найкс", "лайфстилер", "лайфстиллер", "лайф стилер", "лайфстилера", "лайфстил", "дурачьё", "ликс"],
        "Dark Seer": ["ds", "seer", "darkseer", "дс", "сир", "дарк сир", "дарксир", "дарк сер", "дарксер", "дарксира"],
        "Clinkz": ["bone fletcher", "bonefletcher", "клинкз", "клинкс", "клинкза", "бонфлетчер"],
        "Omniknight": ["omniknight", "омник", "омнинайт", "омни найт", "омникнайт", "омника"],
        "Enchantress": ["ench", "enchant", "энча", "энчи", "энчантресс", "энчантрес", "энчантресса", "энчантресу", "олень"],
        "Huskar": ["husk", "хускар", "хаск", "хаскарл", "хускара", "хаскар"],
        "Night Stalker": ["ns", "nstalker", "nightstalker", "нс", "найт сталкер", "найтсталкер", "сталкер", "ночной", "ночник", "найт трахер", "найттрахер", "найт сосинг", "найтсосинг"],
        "Broodmother": ["brood", "spider", "бруд", "бруда", "бруд мазер", "бродмазер", "брудмазер", "паук", "паучиха", "брудское", "за брудское", "забрудское"],
        "Bounty Hunter": ["bh", "bounty", "bountyhunter", "бх", "баунти", "баунти хантер", "баунтихантер", "баунти хантера"],
        "Weaver": ["weaver", "вивер", "вивера", "жук"],
        "Jakiro": ["jakiro", "джакиро", "джакира"],
        "Batrider": ["bat", "batrider", "бэт", "батрайдер", "бэтрайдер", "батрайдера", "бэтрайдера"],
        "Chen": ["chen", "чен", "чена", "член"],
        "Spectre": ["spectra", "спектра", "спектр", "спектру"],
        "Doom": ["doombringer", "дум", "думбрингер", "дума", "задумался"],
        "Ancient Apparition": ["aa", "ancient", "ancientapparition", "аа", "древний", "анциент апарейшн", "анциент аппарейшн", "анциент апариш", "анциент апарэйшн", "энсиент апарейшн"],
        "Ursa": ["урса", "урсу", "медведь"],
        "Spirit Breaker": ["sb", "spiritbreaker", "bara", "barathrum", "сб", "бара", "баратрум", "спирит брейкер", "спиритбрейкер", "спирит бр", "пиво", "хочу пиво", "хочупиво", "бару"],
        "Gyrocopter": ["gyro", "gyrocopter", "гиро", "гира", "гирик", "гирокоптер", "гирокоптера", "гироскоп"],
        "Alchemist": ["alchemist", "алхим", "алхимик", "алхимика", "алкаш"],
        "Silencer": ["силенсер", "силенс", "сайленсер", "сайленс", "сайленсера", "силенсера"],
        "Outworld Destroyer": ["od", "outworld devourer", "outworlddevourer", "outworld devastator", "devastator", "ow", "од", "аутворлд", "аутворлд дестроер", "аутворлд девоуэр", "аутворлд девастатор", "оув", "оуд", "аутворлд девастатор", "говно"],
        "Lycan": ["lycan", "ликан", "ликана", "волк", "бешаная псина", "бешанаяпсина", "баря"],
        "Brewmaster": ["brew", "брю", "брюмастер", "брюмастера", "брювмастер", "панда", "пивное пузо", "пивноепузо"],
        "Shadow Demon": ["sd", "shadowdemon", "сд", "шд", "шадоу демон", "шэдоу демон", "шадов демон", "шадоудемон", "демон"],
        "Lone Druid": ["ld", "lonedruid", "lone", "druid", "лд", "друид", "лон друид", "лоун друид", "лондруид", "лоундруид", "друида"],
        "Chaos Knight": ["ck", "chaos", "chaosknight", "хаос", "хаос найт", "кейос найт"],
        "Meepo": ["мипо", "мепо", "мипа", "мипо", "мипо не герой", "мипонегерой", "meeponegeroi"],
        "Treant Protector": ["treant", "treantprotector", "tprotector", "трент", "трэнт", "трент протектор", "трентпротектор", "дерево", "трента"],
        "Ogre Magi": ["ogre", "ogremagi", "огр", "огр маги", "огр маг", "огрмаги", "огра", "огрыч"],
        "Undying": ["андаинг", "андаин", "андайинг", "андаинга", "зомби"],
        "Rubick": ["rubik", "рубик", "рубика", "сайвол", "рубикс"],
        "Disruptor": ["dis", "disrupt", "дизраптор", "дисраптор", "дис", "дизрап", "дисраптер", "дизраптер", "дизраптора", "дисраптора"],
        "Nyx Assassin": ["nyx", "nyxassassin", "никс", "никс ассасин", "никсассасин", "никса", "ныкс", "нюкс", "усатый жук", "stray228", "усатыйжук"],
        "Naga Siren": ["naga", "nagasiren", "siren", "нага", "нага сирена", "нагасирена", "сирена", "нагу", "вичблэйд", "вичь блэйд"],
        "Keeper of the Light": ["kotl", "keeper", "keeperofthelight", "кол", "котл", "кипер", "кеепер", "киппер", "кипер оф зе лайт", "кеепер оф зе лайт", "кипера"],
        "Io": ["wisp", "ио", "виспа", "вспышка", "виспик"],
        "Visage": ["визаж", "визажа"],
        "Slark": ["сларк", "слаарк", "слэрк", "слорк", "слака", "слурк", "слака", "дахак", "режу раков", "режураков"],
        "Medusa": ["medu", "meduza", "медуза", "медузу"],
        "Troll Warlord": ["troll", "trollwarlord", "tw", "тв", "трол", "тролль", "тролл", "тролль варлорд", "тролл варлорд", "троль", "тролльвар", "тролля"],
        "Centaur Warrunner": ["centaur", "cent", "centaurwarrunner", "кент", "кентавр", "центаур", "кентавр варраннер", "центавр варраннер", "кентавра"],
        "Magnus": ["mag", "магнус", "магн", "магнуса", "магнусу", "носорог"],
        "Timbersaw": ["timber", "tim", "тимбер", "тим", "тимберсо", "тимберсав", "тимберсау", "тимбер со", "тимбера", "пила", "бензопила"],
        "Bristleback": ["bb", "bristle", "бб", "бристл", "бристлбек", "бристлбэк", "бристл бэк", "бристл бек", "бристлбэка", "бристля", "туз", "кабан"],
        "Tusk": ["таск", "тус", "туск", "туска", "морж"],
        "Skywrath Mage": ["sky", "skywrath", "skywrathmage", "sm", "скай", "скайрас", "скайвраф", "скайвратч", "скайрат", "скай мейдж", "скайрас маг", "скайрас мейдж", "скайвраф маг", "скайвраф мейдж", "скайвратч мейдж"],
        "Abaddon": ["aba", "абаддон", "абадон", "аба", "абаддона", "абаддон", "абаддонн"],
        "Elder Titan": ["et", "eldertitan", "elder", "ет", "элдер", "элдер титан", "элдертитан", "элдер тайтан", "старый титан", "титан", "элдера", "сисян"],
        "Legion Commander": ["lc", "legion", "legioncommander", "лк", "легион", "легион командер", "легион коммандер", "легион командир", "легионка", "легиона"],
        "Techies": ["текис", "текиз", "техис", "техайз", "ща начнётся", "щаначнётся", "марк"],
        "Ember Spirit": ["ember", "emberspirit", "эмбер", "эмбир", "эмбэр", "эмбер спирит", "эмберспирит", "эмбера", "эмберка", "огонька"],
        "Earth Spirit": ["earthspirit", "earth", "эрт", "эрт спирит", "эртспирит", "земля спирит", "камень", "эсп", "эрта", "ерф", "ерфа", "эрфа", "эрф"],
        "Underlord": ["pit lord", "pitlord", "ul", "андерлорд", "андер лорд", "ундерлорд", "пит лорд", "питлорд", "лорд", "андерлорда"],
        "Terrorblade": ["tb", "terror", "terrorblade", "тб", "террор", "терор", "террорблейд", "терроблейд", "террорблэйд", "террор блейд", "терроблэйд", "тереблейд", "террорблейда", "яторо"],
        "Phoenix": ["phenix", "феникс", "фоникс", "фениска", "феникса", "птица"],
        "Oracle": ["orc", "оракул", "оракула", "оракл", "оракла"],
        "Winter Wyvern": ["ww", "wyvern", "winterwyvern", "вв", "винтер", "винтер вайверн", "винтервайверн", "винтер виверн", "виверна", "вайверн", "виверн", "винтер вивирн"],
        "Arc Warden": ["arc", "aw", "arcwarden", "арк", "арка", "арк варден", "аркварден", "арк вардэн", "арк вардена", "аркварден"],
        "Monkey King": ["mk", "monkey", "monkeyking", "мк", "манки", "манки кинг", "манкикинг", "манкей", "манкей кинг", "обезьяна", "манки кинга"],
        "Dark Willow": ["dw", "willow", "darkwillow", "дв", "виллоу", "вилоу", "виллоа", "дарк виллоу", "дарквиллоу", "дарк вилоу", "виллоу"],
        "Pangolier": ["pango", "панго", "пангольер", "пангол", "пангалер", "панголиер", "панголь", "панголин", "пангольера", "пангольеру"],
        "Grimstroke": ["grim", "грим", "гримсток", "гримстрок", "гримсторк", "гримстроук", "гримстоук", "гримстока"],
        "Hoodwink": ["hood", "hw", "худвинк", "худ", "худвик", "худвинка", "хутвинк", "худвинку", "белка"],
        "Void Spirit": ["voidspirit", "vspirit", "войд спирит", "войдспирит", "воид спирит", "вспирит", "войд спирита"],
        "Snapfire": ["snap", "снап", "снапфаер", "снапфайер", "снапфайр", "снэпфайр", "снэп", "снепфайр", "бабка", "снапы"],
        "Mars": ["марс", "марса"],
        "Dawnbreaker": ["dawn", "dawnbreaker", "даун", "доунбрейкер", "даунбрейкер", "домбрейкер", "домбрейк", "дон брейкер", "доунбрейк", "молот", "рассвет"],
        "Marci": ["марси", "мерси", "марсик"],
        "Primal Beast": ["pb", "primal", "primalbeast", "пб", "примал", "примал бист", "прималбист", "примала"],
        "Muerta": ["муэрта", "муерта", "мюерта", "мьюерта"],
        "Largo": ["ларго", "ларга", "певец", "лягушатник"],
        "Kez": ["кез", "кеза"],
        "Ringmaster": ["ring", "rm", "ringmaster", "рм", "ринг", "рингмастер", "ринг мастер", "ринмастер", "цирк", "рингмастера"],
        "Bex & Bogg": ["bex", "bogg", "bex and bogg", "bex bogg", "бекс", "бог", "бекс и бог", "бекс бог", "бекс энд бог", "бекс боог", "бекса"],
    }

    @classmethod
    def _hero_alias_map(cls) -> dict:
        """нормализованный алиас -> каноническое имя (собирается один раз)."""
        cached = cls.__dict__.get("_hero_alias_cache")
        if cached is not None:
            return cached
        amap = {}
        for canon, aliases in cls._HERO_ALIASES.items():
            for a in [canon, *aliases]:
                key = cls._norm_hero(a)
                if key:
                    amap.setdefault(key, canon)
        cls._hero_alias_cache = amap
        return amap

    @staticmethod
    def _norm_hero(text: str) -> str:
        """lower-case + убираем всё кроме букв/цифр: "Nature's Prophet" -> "naturesprophet"."""
        return re.sub(r"[^a-z0-9а-яё]", "", str(text).lower().replace("&", "and"))

    def _find_hero(self, query: str):
        """Ищет героя по имени. Сначала точное совпадение (как в словаре), потом алиасы, потом частичное."""
        q = self._norm_hero(query)
        if not q:
            return None, None

        norm_map = {hid: self._norm_hero(name) for hid, name in self.heroes.items()}

        for hid, n in norm_map.items():
            if n == q:
                return hid, self.heroes[hid]

        alias = self._hero_alias_map().get(q)
        if alias:
            an = self._norm_hero(alias)
            for hid, n in norm_map.items():
                if n == an:
                    return hid, self.heroes[hid]

        def pick(cands):
            if not cands:
                return None
            hid = min(cands, key=lambda h: len(self.heroes[h]))
            return hid, self.heroes[hid]

        prefix = [h for h, n in norm_map.items() if n.startswith(q)]
        if prefix:
            return pick(prefix)

        word_prefix = [
            h for h, name in self.heroes.items()
            if any(self._norm_hero(w).startswith(q) for w in re.split(r"[\s\-]+", name))
        ]
        if word_prefix:
            return pick(word_prefix)

        contains = [h for h, n in norm_map.items() if q in n]
        if contains:
            return pick(contains)

        return None, None

    @loader.command(
        en_doc="- hero stats: last 20 games or all-time with -all",
        ru_doc="- статистика героя: последние 20 игр или вся с -all",
        ua_doc="- статистика героя: останні 20 ігор або вся з -all",
    )
    async def herocmd(self, message: Message):
        args = utils.get_args_raw(message)
        if not args:
            return await self._rich(
                message,
                "<p>Используй: <code>.hero &lt;имя героя&gt; [-all]</code></p>"
            )

        parts = args.split()
        mode_all = any(p.lower() == "-all" for p in parts)
        hero_query = " ".join(p for p in parts if p.lower() != "-all").strip()

        hero_id, hero_name = self._find_hero(hero_query)

        hero_icon = self.hero_emojis.get(hero_name, "")

        if not hero_id:
            return await self._rich(message, self._rich_note("Герой не найден"))

        account_id = self.config["PLAYER_ID"]
        if not account_id:
            return await self._rich(message, self._rich_note("Не задан Steam ID"))

        try:
            if mode_all:
                heroes_stats = await self._get_json_async(
                    f"/players/{account_id}/heroes"
                )

                hero_data = next(
                    (h for h in heroes_stats if h["hero_id"] == hero_id),
                    None
                )

                if not hero_data:
                    return await self._rich(message, self._rich_note("Нет данных по герою"))

                games = hero_data["games"]
                wins = hero_data["win"]
                losses = games - wins
                winrate = round((wins / games) * 100, 1) if games else 0
                total_wr = winrate
                total_wr_color = "🟢" if total_wr >= 55 else "🟡" if total_wr >= 50 else "🔴"

                matches = await self._get_json_async(
                    f"/players/{account_id}/matches",
                    params={"hero_id": hero_id, "limit": 100},
                )

                total_kills = sum(m["kills"] for m in matches)
                total_deaths = sum(m["deaths"] for m in matches)
                total_assists = sum(m["assists"] for m in matches)

                total_games = len(matches)
                avg_k = round(total_kills / total_games, 1) if total_games else 0
                avg_d = round(total_deaths / total_games, 1) if total_games else 0
                avg_a = round(total_assists / total_games, 1) if total_games else 0

                html = self._hero_html(
                    hero_icon, hero_name, "Вся статистика",
                    games, wins, losses, total_wr, total_wr_color,
                    f"{avg_k} / {avg_d} / {avg_a}", "Средний KDA (≈100 игр)",
                    buttons=self._hero_buttons(account_id, hero_name),
                )
                return await self._rich(message, html, self._hero_legacy(
                    hero_icon, hero_name, "Вся статистика",
                    games, wins, losses, total_wr, total_wr_color,
                    f"{avg_k} / {avg_d} / {avg_a}", "Средний KDA (≈100 игр)",
                ), markup=self._hero_inline_markup(account_id))

            matches = await self._get_json_async(
                f"/players/{account_id}/matches",
                params={"hero_id": hero_id, "limit": 20},
            )

            if not matches:
                return await self._rich(
                    message,
                    self._rich_note("Нет матчей на этом герое")
                )

            total = len(matches)
            wins = sum(1 for m in matches if self.is_win(m))
            losses = total - wins
            winrate = round((wins / total) * 100, 1) if total else 0
            recent_wr = winrate
            recent_wr_color = "🟢" if recent_wr >= 55 else "🟡" if recent_wr >= 50 else "🔴"

            total_kills = sum(m["kills"] for m in matches)
            total_deaths = sum(m["deaths"] for m in matches)
            total_assists = sum(m["assists"] for m in matches)

            avg_k = round(total_kills / total, 1) if total else 0
            avg_d = round(total_deaths / total, 1) if total else 0
            avg_a = round(total_assists / total, 1) if total else 0

            html = self._hero_html(
                hero_icon, hero_name, "Последние 20 игр",
                total, wins, losses, recent_wr, recent_wr_color,
                f"{avg_k} / {avg_d} / {avg_a}", "Средний KDA",
                buttons=self._hero_buttons(account_id, hero_name),
            )
            return await self._rich(message, html, self._hero_legacy(
                hero_icon, hero_name, "Последние 20 игр",
                total, wins, losses, recent_wr, recent_wr_color,
                f"{avg_k} / {avg_d} / {avg_a}", "Средний KDA",
            ), markup=self._hero_inline_markup(account_id))

        except Exception as e:
            return await self._rich(message, self._rich_note(f"Ошибка hero: {escape(str(e))}"))

    @loader.command(
        en_doc="- compare your stats with another player",
        ru_doc="- сравнить статистику с другим игроком",
        ua_doc="- порівняти статистику з іншим гравцем",
    )
    async def comparecmd(self, message: Message):
        args = utils.get_args_raw(message)
        my_raw = self.config["PLAYER_ID"]

        if not my_raw:
            return await self._rich(message, self._rich_note("Не задан PLAYER_ID", '<tg-emoji emoji-id="5375557664396835394">❌</tg-emoji>'))

        if not args:
            return await self._rich(message, self._rich_note("Укажи SteamID или account_id игрока"))

        try:
            my_id = self._to_account_id(int(my_raw))
            other_id = self._to_account_id(int(args.strip()))

            my_matches = await self._get_json_async(
                f"/players/{my_id}/matches",
                params={"limit": 100},
            )

            other_matches = await self._get_json_async(
                f"/players/{other_id}/matches",
                params={"limit": 100},
            )

            if not my_matches or not other_matches:
                return await self._rich(message, self._rich_note("У одного из игроков нет матчей", '<tg-emoji emoji-id="5375557664396835394">❌</tg-emoji>'))

            def calc_stats(matches):
                games = len(matches)
                wins = sum(1 for m in matches if self.is_win(m))
                kills = sum(m["kills"] for m in matches)
                deaths = sum(m["deaths"] for m in matches)
                assists = sum(m["assists"] for m in matches)

                kda = round((kills + assists) / max(1, deaths), 2)
                winrate = round(wins / games * 100, 1)

                return games, wins, winrate, kda

            my_games, my_wins, my_wr, my_kda = calc_stats(my_matches)
            o_games, o_wins, o_wr, o_kda = calc_stats(other_matches)

            html = (
                '<h2><tg-emoji emoji-id="5240271820979981346">⚔️</tg-emoji> Сравнение игроков</h2>'
                "<table bordered striped compact>"
                '<tr><th align="center"> <tg-emoji emoji-id="5294325496228620537">🤨</tg-emoji> Что</th>'
                '<th align="center"><tg-emoji emoji-id="5425013375291629746">😳</tg-emoji> Ты</th>'
                '<th align="center"><tg-emoji emoji-id="6021829047057652150">🧍‍♀️</tg-emoji> Оппонент</th></tr>'
                f'<tr><td><tg-emoji emoji-id="5375437280758496345">🎮</tg-emoji> Матчей</td><td align="center">{my_games}</td><td align="center">{o_games}</td></tr>'
                f'<tr><td><tg-emoji emoji-id="5456498809875995940">🏆</tg-emoji> Побед</td><td align="center">{my_wins} ({my_wr}%)</td><td align="center">{o_wins} ({o_wr}%)</td></tr>'
                f'<tr><td><tg-emoji emoji-id="5240271820979981346">⚔️</tg-emoji> KDA</td><td align="center"><b>{my_kda}</b></td><td align="center"><b>{o_kda}</b></td></tr>'
                "</table>"
                + self._btn_row(
                    self._url_btn("<tg-emoji emoji-id=5818715087237549366>👤</tg-emoji> Мой профиль", self._player_opendota_url(my_id), "primary"),
                    self._url_btn("<tg-emoji emoji-id=5467412991790043938>🆚</tg-emoji> Профиль оппонента", self._player_opendota_url(other_id), "success"),
                )
                + self._btn_row(self._copy_btn("<tg-emoji emoji-id=5408946052961170713>📋</tg-emoji> Скопировать ID оппонента", str(other_id)))
            )

            legacy = (
                f'<blockquote><tg-emoji emoji-id="5240271820979981346">⚔️</tg-emoji> СРАВНЕНИЕ ИГРОКОВ\n'
                f'<tg-emoji emoji-id="5425013375291629746">😳</tg-emoji> <b>Ты</b>\n'
                f'<tg-emoji emoji-id="5375437280758496345">🎮</tg-emoji> Матчей: {my_games}\n'
                f'<tg-emoji emoji-id="5456498809875995940">🏆</tg-emoji> Побед: {my_wins} ({my_wr}%)\n'
                f'<tg-emoji emoji-id="5240271820979981346">⚔️</tg-emoji> KDA: {my_kda}\n\n'
                f'<tg-emoji emoji-id="6021829047057652150">🧍‍♀️</tg-emoji> <b>Оппонент</b>\n'
                f'<tg-emoji emoji-id="5375437280758496345">🎮</tg-emoji> Матчей: {o_games}\n'
                f'<tg-emoji emoji-id="5456498809875995940">🏆</tg-emoji> Побед: {o_wins} ({o_wr}%)\n'
                f'<tg-emoji emoji-id="5240271820979981346">⚔️</tg-emoji> KDA: {o_kda}\n'
                f"</blockquote>"
            )
            await self._rich(message, html, legacy)

        except Exception as e:
            await self._rich(message, self._rich_note(f"Ошибка compare: {escape(str(e))}"))

    async def _collect_vs_data(self, my_id: int, other_id: int, limit: int = 100):
        my_matches = await self._get_json_async(
            f"/players/{my_id}/matches",
            params={"limit": limit},
        )
        if not my_matches:
            return {"matches": [], "against": [], "together": []}

        against = []
        together = []

        for m in my_matches:
            try:
                match_data = await asyncio.to_thread(self._get_match_data, str(m["match_id"]))
            except Exception:
                continue
            await asyncio.sleep(0.1)

            players = match_data.get("players", [])
            my_p = next((p for p in players if p.get("account_id") == my_id), None)
            other_p = next((p for p in players if p.get("account_id") == other_id), None)

            if not my_p or not other_p:
                continue

            same_team = (my_p["player_slot"] < 128) == (other_p["player_slot"] < 128)
            my_win = self.is_win(my_p)

            entry = {
                "match_id": m["match_id"],
                "my_win": my_win,
                "my_hero": self.heroes.get(my_p["hero_id"], "?"),
                "other_hero": self.heroes.get(other_p["hero_id"], "?"),
                "my_kda": f"{my_p['kills']}/{my_p['deaths']}/{my_p['assists']}",
                "other_kda": f"{other_p['kills']}/{other_p['deaths']}/{other_p['assists']}",
                "duration": match_data.get("duration", 0),
                "start_time": match_data.get("start_time", 0),
                "my_rank": my_p.get("rank_tier"),
                "game_mode": match_data.get("game_mode", m.get("game_mode")),
                "lobby_type": match_data.get("lobby_type", m.get("lobby_type")),
            }

            if same_team:
                together.append(entry)
            else:
                against.append(entry)

        return {
            "matches": against + together,
            "against": against,
            "together": together,
        }

    def _build_vs_pages(self, data, mode: str = "against", per_page: int = 5):
        if mode == "against":
            matches = data["against"]
            title = '⚔️ Личные встречи — против'
        elif mode == "together":
            matches = data["together"]
            title = '🤝 Личные встречи — вместе'
        else:
            matches = data["matches"]
            title = '🎮 Личные встречи — все'

        total = len(matches)
        wins = sum(1 for m in matches if m["my_win"])
        losses = total - wins
        wr = round(wins / total * 100, 1) if total else 0

        pages = []

        if total == 0:
            pages.append({
                "text": f'<b>{title}</b>\n\nМатчей не найдено',
                "match_ids": [],
            })
            return pages

        for i in range(0, total, per_page):
            chunk = matches[i:i + per_page]

            text = (
                f'<b>{title}</b>\n'
                f'<blockquote>'
                f'<tg-emoji emoji-id="5375437280758496345">🎮</tg-emoji> Всего: <b>{total}</b> | '
                f'<tg-emoji emoji-id="5429381339851796035">✅</tg-emoji> {wins} | '
                f'<tg-emoji emoji-id="5352703271536454445">❌</tg-emoji> {losses} | '
                f'<tg-emoji emoji-id="5244837092042750681">📈</tg-emoji> {wr}%'
                f'</blockquote>\n\n'
            )

            for m in chunk:
                win = (
                    '<tg-emoji emoji-id="5429381339851796035">✅</tg-emoji> Победа'
                    if m["my_win"]
                    else '<tg-emoji emoji-id="5352703271536454445">❌</tg-emoji> Поражение'
                )

                my_icon = self.hero_emojis.get(m["my_hero"], "")
                other_icon = self.hero_emojis.get(m["other_hero"], "")
                match_time = self._format_match_time(m.get("start_time", 0))
                duration = f'{m["duration"] // 60}:{m["duration"] % 60:02d}'

                rank_str = self._format_rank(m.get("my_rank"))
                rank_line = f"Ранг: {rank_str}\n" if rank_str else ""
                mode_str = self._format_game_mode(m.get("game_mode"), m.get("lobby_type"))
                mode_line = f"Режим игры: {mode_str}\n" if mode_str else ""

                text += (
                    f"<blockquote>"
                    f"<b>Матч <code>{m['match_id']}</code></b>\n"
                    f"Ты: {my_icon} {m['my_hero']} — {m['my_kda']}\n"
                    f"Он: {other_icon} {m['other_hero']} — {m['other_kda']}\n"
                    f"{rank_line}"
                    f"{mode_line}"
                    f"{win}\n"
                    f'Время: {match_time} | <tg-emoji emoji-id="5375363394436109945">🕖</tg-emoji> {duration}'
                    f"</blockquote>\n\n"
                )

            pages.append({
                "text": text,
                "match_ids": [str(m["match_id"]) for m in chunk],
            })

        return pages

    def _vs_markup(self, page: int, total: int, my_id: int, other_id: int, mode: str = "against"):
        def mode_btn(label, mode_key):
            style = "danger" if mode == mode_key else "primary"
            return self._btn(label, style=style, callback=self.vs_mode, args=(page, mode_key))

        return [
            [
                mode_btn("⚔️ Против", "against"),
                mode_btn("🤝 Вместе", "together"),
                mode_btn("🎮 Все", "all"),
            ],
            [
                self._btn("◀️", style="primary", callback=self.vs_prev, args=(page, mode)),
                self._btn(f"{page+1}/{total}", style="primary", callback=self._noop),
                self._btn("▶️", style="primary", callback=self.vs_next, args=(page, mode)),
            ],
            [
                self._btn("📊 Противник", style="success", url=self._player_opendota_url(other_id)),
                self._btn("👤 Мой профиль", style="success", url=self._player_opendota_url(my_id)),
            ],
            [
                self._btn("❌ Закрыть", style="danger", action="close"),
            ],
        ]

    async def vs_prev(self, call, page: int, mode: str):
        msg_id = str(call.inline_message_id)
        payload = self._vs_cache.get(msg_id)
        if not payload:
            return
        pages = self._build_vs_pages(payload["data"], mode=mode)
        page = max(0, page - 1)
        await call.edit(
            pages[page]["text"],
            reply_markup=self._vs_markup(page, len(pages), payload["my_id"], payload["other_id"], mode),
        )
        payload["pages"] = pages
        payload["mode"] = mode

    async def vs_next(self, call, page: int, mode: str):
        msg_id = str(call.inline_message_id)
        payload = self._vs_cache.get(msg_id)
        if not payload:
            return
        pages = self._build_vs_pages(payload["data"], mode=mode)
        page = min(len(pages) - 1, page + 1)
        await call.edit(
            pages[page]["text"],
            reply_markup=self._vs_markup(page, len(pages), payload["my_id"], payload["other_id"], mode),
        )
        payload["pages"] = pages
        payload["mode"] = mode

    async def vs_mode(self, call, page: int, mode: str):
        msg_id = str(call.inline_message_id)
        payload = self._vs_cache.get(msg_id)
        if not payload:
            return
        pages = self._build_vs_pages(payload["data"], mode=mode)
        page = min(page, len(pages) - 1)
        await call.edit(
            pages[page]["text"],
            reply_markup=self._vs_markup(page, len(pages), payload["my_id"], payload["other_id"], mode),
        )
        payload["pages"] = pages
        payload["mode"] = mode

    @loader.command(
        en_doc="- head-to-head stats vs another player",
        ru_doc="- статистика личных встреч против игрока",
        ua_doc="- статистика особистих зустрічей проти гравця",
    )
    async def vscmd(self, message: Message):
        args = utils.get_args_raw(message)
        my_raw = self.config["PLAYER_ID"]

        if not my_raw:
            return await utils.answer(message, '<tg-emoji emoji-id="5390972675684337321">🤐</tg-emoji> Не задан PLAYER_ID')
        if not args or not args.isdigit():
            return await utils.answer(message, "Используй: .vs <account_id противника>")

        target = message
        try:
            my_id = self._to_account_id(int(my_raw))
            other_id = self._to_account_id(int(args.strip()))

            loading = await utils.answer(
                message,
                '<tg-emoji emoji-id="5454014806950429357">⚔️</tg-emoji> Собираю данные матчей, это может занять несколько минут…',
            )
            if isinstance(loading, (list, tuple)):
                loading = loading[0] if loading else None
            target = loading if loading is not None else message

            data = await self._collect_vs_data(my_id, other_id, limit=200)

            if not data["matches"]:
                return await utils.answer(
                    target,
                    f'<tg-emoji emoji-id="5390972675684337321">🤐</tg-emoji> Не найдено матчей с игроком <code>{other_id}</code>'
                )

            pages = self._build_vs_pages(data, mode="against")

            msg = await utils.answer(
                target,
                pages[0]["text"],
                reply_markup=self._vs_markup(0, len(pages), my_id, other_id, mode="against"),
            )

            msg_id = str(msg.inline_message_id)
            self._vs_cache[msg_id] = {
                "pages": pages,
                "data": data,
                "my_id": my_id,
                "other_id": other_id,
                "mode": "against",
            }

        except Exception as e:
            await utils.answer(target, f'<tg-emoji emoji-id="5390972675684337321">🤐</tg-emoji> Ошибка: {e}')

    def _get_match_data(self, match_id: str):
        last_error = None
        for attempt in range(4):
            try:
                response = requests.get(f"{API_URL}/matches/{match_id}", timeout=25)
                if response.status_code == 429 or response.status_code >= 500:
                    last_error = ValueError(f"OpenDota: HTTP {response.status_code}")
                    time.sleep(2 + attempt * 3)
                    continue
                data = response.json()
                if isinstance(data, dict) and "match_id" in data:
                    return data
                raise ValueError("Матч не найден")
            except (requests.Timeout, requests.ConnectionError) as e:
                last_error = e
                time.sleep(1 + attempt)
        raise last_error or ValueError("Матч не найден")

    def _format_match_text_legacy(self, match_data, match_id: str):
        duration = f"{match_data['duration'] // 60}:{match_data['duration'] % 60:02d}"
        radiant_win = match_data.get("radiant_win", False)
        result = (
            '<tg-emoji emoji-id="5368338090660209672">🌿</tg-emoji> Radiant Победа'
            if radiant_win
            else '<tg-emoji emoji-id="5397751602956239123">🔥</tg-emoji> Dire Победа'
        )

        radiant, dire = [], []
        for p in match_data.get("players", []):
            hero_name = self.heroes.get(p["hero_id"], f"Unknown({p['hero_id']})")
            hero_icon = self.hero_emojis.get(hero_name, "")
            kda = f"{p['kills']}/{p['deaths']}/{p['assists']}"
            gpm = p.get("gold_per_min", 0)
            xpm = p.get("xp_per_min", 0)
            net = p.get("total_gold", 0)
            hero_damage = p.get("hero_damage", 0)
            account_id = p.get("account_id", "N/A")

            def _extract_items(player):
                main = [0] * 6
                backpack = [0] * 3

                def set_slot(idx, val):
                    if val in (None, 0):
                        return
                    if 0 <= idx <= 5 and not main[idx]:
                        main[idx] = val
                    elif 6 <= idx <= 8 and not backpack[idx - 6]:
                        backpack[idx - 6] = val

                for i in range(6):
                    set_slot(i, player.get(f"item_{i}"))
                    set_slot(i, player.get(f"item{i}"))

                for i in range(3):
                    set_slot(6 + i, player.get(f"item_{6 + i}"))
                    set_slot(6 + i, player.get(f"backpack_{i}"))
                    set_slot(6 + i, player.get(f"backpack{i}"))

                for k, v in player.items():
                    if v in (None, 0) or not isinstance(k, str):
                        continue
                    if k.startswith("item_") and k[5:].isdigit():
                        set_slot(int(k[5:]), v)
                    elif k.startswith("item") and k[4:].isdigit():
                        set_slot(int(k[4:]), v)
                    elif k.startswith("backpack_") and k[9:].isdigit():
                        set_slot(6 + int(k[9:]), v)
                    elif k.startswith("backpack") and k[8:].isdigit():
                        set_slot(6 + int(k[8:]), v)

                items_list = player.get("items")
                if isinstance(items_list, list) and items_list:
                    for x in items_list:
                        if isinstance(x, int):
                            if x and x not in main and len([v for v in main if v]) < 6:
                                idx = main.index(0)
                                main[idx] = x
                            elif x and x not in backpack and len([v for v in backpack if v]) < 3:
                                idx = backpack.index(0)
                                backpack[idx] = x
                        elif isinstance(x, dict):
                            iid = x.get("item_id") or x.get("itemId") or x.get("id")
                            if iid in (None, 0):
                                continue
                            slot = x.get("slot") or x.get("item_slot")
                            is_backpack = x.get("backpack") or x.get("is_backpack") or x.get("in_backpack")
                            if isinstance(slot, int):
                                set_slot(slot, iid)
                            elif is_backpack:
                                if 0 in backpack:
                                    backpack[backpack.index(0)] = iid
                            else:
                                if 0 in main:
                                    main[main.index(0)] = iid

                backpack_list = player.get("backpack")
                if isinstance(backpack_list, list) and backpack_list:
                    for x in backpack_list:
                        if isinstance(x, int):
                            if x and x not in backpack and 0 in backpack:
                                backpack[backpack.index(0)] = x
                        elif isinstance(x, dict):
                            iid = x.get("item_id") or x.get("itemId") or x.get("id")
                            if iid in (None, 0):
                                continue
                            if 0 in backpack:
                                backpack[backpack.index(0)] = iid

                return main, backpack

            main_item_ids, backpack_item_ids = _extract_items(p)

            def format_items(ids):
                out = []
                for iid in ids:
                    if not iid or iid == 0:
                        continue
                    key = iid
                    item_name = None
                    if key in self.items:
                        item_name = self.items[key]
                    else:
                        str_key = str(key)
                        if str_key in self.items:
                            item_name = self.items[str_key]
                    if item_name:
                        item_icon = self.item_emojis.get(
                            item_name,
                            self.item_emojis_norm.get(self._norm_item_name(item_name), "🧩"),
                        )
                        out.append(f"{item_icon} {item_name}")
                    else:
                        out.append(f"🧩 Unknown({iid})")
                return " | ".join(out) if out else "Нет предметов"

            main_items_str = format_items(main_item_ids)
            backpack_items_str = format_items(backpack_item_ids)

            line = (
                f"- <code>{hero_name}</code> {hero_icon} | {kda} | GPM: {gpm} | "
                f"XPM: {xpm} | Net: {net} | Урон: {hero_damage} | Steam ID: <code>{account_id}</code>\n"
                f'  <tg-emoji emoji-id="5445221832074483553">💼</tg-emoji> {main_items_str}\n'
                f"  🎒 {backpack_items_str}"
            )

            if p["player_slot"] < 128:
                radiant.append(line)
            else:
                dire.append(line)

        return (
            f'<blockquote><tg-emoji emoji-id="5217703082099498813">🤬</tg-emoji> Матч <code>{match_id}</code>\n'
            f'<tg-emoji emoji-id="5373236586760651455">⏱️</tg-emoji> Длительность: <code>{duration}</code>\n'
            f"Результат: {result}\n\n"
            f'<tg-emoji emoji-id="5368338090660209672">🌿</tg-emoji> Radiant:\n' + "\n".join(radiant) +
            f'\n\n<tg-emoji emoji-id="5397751602956239123">🔥</tg-emoji> Dire:\n' + "\n".join(dire) +
            f"</blockquote>"
        )


    def _format_match_text(self, match_data, match_id: str):
        duration = f"{match_data['duration'] // 60}:{match_data['duration'] % 60:02d}"
        radiant_win = match_data.get("radiant_win", False)
        result = (
            '<tg-emoji emoji-id="5368338090660209672">🌿</tg-emoji> Radiant Победа'
            if radiant_win
            else '<tg-emoji emoji-id="5397751602956239123">🔥</tg-emoji> Dire Победа'
        )

        radiant, dire = [], []
        radiant_items, dire_items = [], []
        radiant_kills = dire_kills = 0
        radiant_net = dire_net = 0

        players = match_data.get("players", [])
        def _score(pl):
            return (pl.get("kills", 0) + pl.get("assists", 0)) / max(1, pl.get("deaths", 0))
        def _best(indices):
            if not indices:
                return None
            return max(indices, key=lambda j: (_score(players[j]), players[j].get("hero_damage", 0)))

        def _won(pl):
            return (pl.get("player_slot", 0) < 128) == radiant_win

        mvp_idx = _best([j for j, pl in enumerate(players) if _won(pl)])
        loser_idx = _best([j for j, pl in enumerate(players) if not _won(pl)])
        mvp_text = ""
        loser_text = ""
        icon_budget = [60]  

        for idx, p in enumerate(players):
            hero_name = self.heroes.get(p["hero_id"], f"Unknown({p['hero_id']})")
            hero_icon = self.hero_emojis.get(hero_name, "")
            kda = f"{p['kills']}/{p['deaths']}/{p['assists']}"
            gpm = p.get("gold_per_min", 0)
            xpm = p.get("xp_per_min", 0)
            net = p.get("total_gold", 0)
            hero_damage = p.get("hero_damage", 0)
            account_id = p.get("account_id", "N/A")

            def _extract_items(player):
                main = [0] * 6
                backpack = [0] * 3

                def set_slot(idx, val):
                    if val in (None, 0):
                        return
                    if 0 <= idx <= 5 and not main[idx]:
                        main[idx] = val
                    elif 6 <= idx <= 8 and not backpack[idx - 6]:
                        backpack[idx - 6] = val

                for i in range(6):
                    set_slot(i, player.get(f"item_{i}"))
                    set_slot(i, player.get(f"item{i}"))

                for i in range(3):
                    set_slot(6 + i, player.get(f"item_{6 + i}"))
                    set_slot(6 + i, player.get(f"backpack_{i}"))
                    set_slot(6 + i, player.get(f"backpack{i}"))

                for k, v in player.items():
                    if v in (None, 0) or not isinstance(k, str):
                        continue
                    if k.startswith("item_") and k[5:].isdigit():
                        set_slot(int(k[5:]), v)
                    elif k.startswith("item") and k[4:].isdigit():
                        set_slot(int(k[4:]), v)
                    elif k.startswith("backpack_") and k[9:].isdigit():
                        set_slot(6 + int(k[9:]), v)
                    elif k.startswith("backpack") and k[8:].isdigit():
                        set_slot(6 + int(k[8:]), v)

                items_list = player.get("items")
                if isinstance(items_list, list) and items_list:
                    for x in items_list:
                        if isinstance(x, int):
                            if x and x not in main and len([v for v in main if v]) < 6:
                                idx = main.index(0)
                                main[idx] = x
                            elif x and x not in backpack and len([v for v in backpack if v]) < 3:
                                idx = backpack.index(0)
                                backpack[idx] = x
                        elif isinstance(x, dict):
                            iid = x.get("item_id") or x.get("itemId") or x.get("id")
                            if iid in (None, 0):
                                continue
                            slot = x.get("slot") or x.get("item_slot")
                            is_backpack = x.get("backpack") or x.get("is_backpack") or x.get("in_backpack")
                            if isinstance(slot, int):
                                set_slot(slot, iid)
                            elif is_backpack:
                                if 0 in backpack:
                                    backpack[backpack.index(0)] = iid
                            else:
                                if 0 in main:
                                    main[main.index(0)] = iid

                backpack_list = player.get("backpack")
                if isinstance(backpack_list, list) and backpack_list:
                    for x in backpack_list:
                        if isinstance(x, int):
                            if x and x not in backpack and 0 in backpack:
                                backpack[backpack.index(0)] = x
                        elif isinstance(x, dict):
                            iid = x.get("item_id") or x.get("itemId") or x.get("id")
                            if iid in (None, 0):
                                continue
                            if 0 in backpack:
                                backpack[backpack.index(0)] = iid

                return main, backpack

            main_item_ids, backpack_item_ids = _extract_items(p)

            def format_items(ids, icons=True):
                out = []
                for iid in ids:
                    if not iid or iid == 0:
                        continue
                    key = iid
                    item_name = None
                    if key in self.items:
                        item_name = self.items[key]
                    else:
                        str_key = str(key)
                        if str_key in self.items:
                            item_name = self.items[str_key]
                    if item_name:
                        item_icon = self.item_emojis.get(
                            item_name,
                            self.item_emojis_norm.get(self._norm_item_name(item_name), "🧩"),
                        )
                        if icons and icon_budget[0] > 0 and item_icon.startswith("<tg-emoji"):
                            icon_budget[0] -= 1
                            out.append(f"{item_icon} {escape(item_name)}")
                        else:
                            out.append(escape(item_name))
                    else:
                        out.append(f"🧩 Unknown({iid})")
                return " | ".join(out) if out else "Нет предметов"

            main_items_str = format_items(main_item_ids)
            backpack_items_str = format_items(backpack_item_ids, icons=False)

            is_mvp = idx == mvp_idx
            hero_cell = f"{hero_icon} <b>{escape(hero_name)}</b>"
            if idx == loser_idx:
                hero_cell = f"<tg-emoji emoji-id=5046496279702537198>🖤</tg-emoji> <mark>{hero_cell}</mark>"
                loser_text = (
                    f"<p><tg-emoji emoji-id=5046496279702537198>🖤</tg-emoji> <b>Лучший у проигравших:</b> <mark>{hero_icon} {escape(hero_name)}</mark> — "
                    f"<code>{kda}</code>, KDA <b>{round(_score(p), 2)}</b></p>"
                )
            if is_mvp:
                hero_cell = f"<tg-emoji emoji-id=5465511403609659674>👑</tg-emoji> <mark>{hero_cell}</mark>"
                mvp_text = (
                    f"<p><tg-emoji emoji-id=5465511403609659674>👑</tg-emoji> <b>MVP матча:</b> <mark>{hero_icon} {escape(hero_name)}</mark> — "
                    f"<code>{kda}</code>, KDA <b>{round(_score(p), 2)}</b></p>"
                )

            row = (
                "<tr>"
                f"<td>{hero_cell}</td>"
                f'<td align="center"><code>{kda}</code></td>'
                f'<td align="right">{gpm}</td>'
                f'<td align="right">{xpm}</td>'
                f'<td align="right">{net}</td>'
                f'<td align="right">{hero_damage}</td>'
                f"<td><tg-spoiler>{escape(str(account_id))}</tg-spoiler></td>"
                "</tr>"
            )
            item_li = (
                f"<li><b>{escape(hero_name)}</b><br/>"
                f"<tg-emoji emoji-id=5445221832074483553>💼</tg-emoji> {main_items_str}<br/>"
                f"🎒 {backpack_items_str}</li>"
            )

            if p["player_slot"] < 128:
                radiant.append(row)
                radiant_items.append(item_li)
                radiant_kills += p.get("kills", 0)
                radiant_net += net or 0
            else:
                dire.append(row)
                dire_items.append(item_li)
                dire_kills += p.get("kills", 0)
                dire_net += net or 0

        radiant_score = match_data.get("radiant_score", radiant_kills)
        dire_score = match_data.get("dire_score", dire_kills)

        header = (
            "<tr><th>Герой</th><th>KDA</th><th>GPM<a href=\"#legend\">*</a></th><th>XPM</th>"
            "<th>Net</th><th>Урон</th><th>Steam ID</th></tr>"
        )

        start_time = match_data.get("start_time")
        time_line = ""
        if start_time:
            fallback = escape(self._format_match_time(start_time))
            time_line = (
                f'<p><tg-emoji emoji-id=5373236586760651455>⏱️</tg-emoji> '
                f'<tg-time unix="{int(start_time)}" format="wDt">время</tg-time>'
                f' · <tg-time unix="{int(start_time)}" format="r">недавно</tg-time></p>'
            )

        winner_icon = (
            '<tg-emoji emoji-id=5368338090660209672>🌿</tg-emoji>'
            if radiant_win
            else '<tg-emoji emoji-id=5397751602956239123>🔥</tg-emoji>'
        )

        return (
            f"<h2><tg-emoji emoji-id=5217703082099498813>🤬</tg-emoji>Матч<tg-emoji emoji-id=5217703082099498813>🤬</tg-emoji> <code>{escape(str(match_id))}</code></h2>"
            f"<aside>{winner_icon} {'Radiant' if radiant_win else 'Dire'} Победа"
            f"<br/>Счёт: <b>{radiant_score} : {dire_score}</b>"
            f'<cite><tg-emoji emoji-id=5373236586760651455>⏱️</tg-emoji> Длительность {duration}</cite></aside>'
            + time_line
            + mvp_text
            + loser_text
            + "<table bordered compact>"
            f'<caption><tg-emoji emoji-id=5368338090660209672>🌿</tg-emoji> Radiant · убийств {radiant_kills} · Net {radiant_net:,}</caption>'
            + header + "".join(radiant) +
            "</table>"
            "<table bordered compact>"
            f'<caption><tg-emoji emoji-id="5397751602956239123">🔥</tg-emoji> Dire · убийств {dire_kills} · Net {dire_net:,}</caption>'
            + header + "".join(dire) +
            "</table>"
            '<details><summary><tg-emoji emoji-id=5368338090660209672>🌿</tg-emoji> Предметы Radiant</summary><ul>' + "".join(radiant_items) + "</ul></details>"
            '<details><summary><tg-emoji emoji-id=5397751602956239123>🔥</tg-emoji> Предметы Dire</summary><ul>' + "".join(dire_items) + "</ul></details>"
            '<tg-reference name="legend">KDA — убийства / смерти / помощь. GPM и XPM — золото и опыт в минуту, '
            "Net — всего золота, Урон — по героям. Steam ID скрыт спойлером.</tg-reference>"
            + self._btn_row(
                self._url_btn("<tg-emoji emoji-id=5231200819986047254>📊</tg-emoji> OpenDota", self._match_opendota_url(match_id), "primary"),
                self._url_btn("<tg-emoji emoji-id=5233425260858066110>📈</tg-emoji> Dotabuff", f"https://www.dotabuff.com/matches/{match_id}", "success"),
                self._url_btn("<tg-emoji emoji-id=5271912827869737544>🧠</tg-emoji> STRATZ", f"https://stratz.com/matches/{match_id}"),
            )
            + self._btn_row(self._copy_btn("<tg-emoji emoji-id=5408946052961170713>📋</tg-emoji> Скопировать ID матча", str(match_id)))
        )

    def _build_pages(self, matches):
        pages = []
        per_page = 5

        for i in range(0, len(matches), per_page):
            chunk = matches[i:i+per_page]

            text = f'<b><tg-emoji emoji-id="5319120041780726017">🎮</tg-emoji>Последние {len(matches)} игр<tg-emoji emoji-id="5319120041780726017">🎮</tg-emoji>:</b>\n\n'

            for m in chunk:
                hero_name = self.heroes.get(m["hero_id"], f"Unknown({m['hero_id']})")
                hero_icon = self.hero_emojis.get(hero_name, "")
                kda = f"{m['kills']}/{m['deaths']}/{m['assists']}"

                win = (
                    '<tg-emoji emoji-id="5429381339851796035">✅</tg-emoji> Победа'
                    if self.is_win(m)
                    else '<tg-emoji emoji-id="5352703271536454445">❌</tg-emoji> Поражение'
                )

                match_time = self._format_match_time(m.get("start_time", 0))

                duration_sec = m.get("duration")
                duration_str = (
                    f' | <tg-emoji emoji-id="5375363394436109945">🕖</tg-emoji> {duration_sec // 60}:{duration_sec % 60:02d}'
                    if duration_sec
                    else ""
                )

                rank_str = self._format_rank(m.get("average_rank"))
                rank_line = f"Ранг игры: {rank_str}\n" if rank_str else ""
                mode_str = self._format_game_mode(m.get("game_mode"), m.get("lobby_type"))
                mode_line = f"Режим игры: {mode_str}\n" if mode_str else ""

                text += (
                    f"<blockquote>"
                    f"<b>Матч <code>{m['match_id']}</code></b>\n"
                    f"Герой: {hero_icon} {hero_name}\n"
                    f"KDA: {kda} | {win}\n"
                    f"{mode_line}"
                    f"{rank_line}"
                    f"Время: {match_time}{duration_str}"
                    f"</blockquote>\n\n"
                )

            pages.append(
                {
                    "text": text,
                    "match_ids": [str(match["match_id"]) for match in chunk],
                }
            )

        return pages

    def _player_opendota_url(self, player_id):
        return f"https://www.opendota.com/players/{player_id}"

    def _match_opendota_url(self, match_id):
        return f"https://www.opendota.com/matches/{match_id}"

    def _btn(self, text, style="danger", **kwargs):
        return {"text": text, "style": style, **kwargs}

    def _pagination_markup(self, page, total, player_id, match_ids):
        markup = [
            [
                self._btn(
                    "◀️ Назад",
                    style="primary",
                    callback=self.prev_page,
                    args=(page,)
                ),
                self._btn(
                    f"{page+1}/{total}",
                    style="primary",
                    callback=self._noop
                ),
                self._btn(
                    "Вперёд ▶️",
                    style="primary",
                    callback=self.next_page,
                    args=(page,)
                ),
            ],
            [
                self._btn(
                    "📊 Профиль OpenDota",
                    style="success",
                    url=self._player_opendota_url(player_id)
                ),
            ],
            [
                self._btn(
                    "❌ Закрыть",
                    style="danger",
                    action="close"
                )
            ],
        ]

        return markup

    async def _noop(self, call):
        await call.answer()

    async def prev_page(self, call, page: int):
        msg_id = str(call.inline_message_id) if hasattr(call, 'inline_message_id') else call.inline_message_id
        payload = self._pages_cache.get(msg_id)
        if not payload:
            return

        pages = payload["pages"]
        page = max(0, page - 1)

        await call.edit(
            pages[page]["text"],
            reply_markup=self._pagination_markup(
                page,
                len(pages),
                payload["player_id"],
                pages[page]["match_ids"],
            )
        )

    async def next_page(self, call, page: int):
        msg_id = str(call.inline_message_id) if hasattr(call, 'inline_message_id') else call.inline_message_id
        payload = self._pages_cache.get(msg_id)
        if not payload:
            return

        pages = payload["pages"]
        page = min(len(pages) - 1, page + 1)

        await call.edit(
            pages[page]["text"],
            reply_markup=self._pagination_markup(
                page,
                len(pages),
                payload["player_id"],
                pages[page]["match_ids"],
            )
        )