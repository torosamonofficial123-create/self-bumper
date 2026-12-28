import os
import sys
import asyncio
import random
import datetime
import traceback
from zoneinfo import ZoneInfo
from dotenv import load_dotenv
import discord
import discord.state
from aiohttp import web

# ==========================================
# 0. ライブラリ依存の確認とモンキーパッチ（discord.py-self 前提）
# ==========================================
try:
    import discord.commands as abc_commands
    SlashCommandClass = getattr(abc_commands, "SlashCommand", None)
    print("📦 [インポート成功] discord.commands.SlashCommand を検出しました。", flush=True)
except (ImportError, AttributeError) as e:
    SlashCommandClass = None
    print(f"⚠️ [互換性警告] discord.commands.SlashCommand が見つかりません: {e}", file=sys.stderr, flush=True)

if hasattr(discord.state.ConnectionState, "parse_ready_supplemental"):
    def completely_replaced_parse_ready_supplemental(self, data):
        print("🛠️ [パッチログ] parse_ready_supplemental を検知。安全化を適用。", flush=True)
        self.pending_payments = {}
        if not hasattr(self, "_presences"):
            self._presences = {}
        return None

    discord.state.ConnectionState.parse_ready_supplemental = completely_replaced_parse_ready_supplemental
else:
    print("ℹ️ [パッチスキップ] ConnectionState.parse_ready_supplemental は存在しません。", flush=True)


# ==========================================
# 1. 環境変数の読み込みと入力バリデーション
# ==========================================
load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
CHANNEL_ID_STR = os.getenv("TARGET_CHANNEL_ID")
PORT_STR = os.getenv("PORT", "10000")
TIMEZONE_NAME = os.getenv("TIMEZONE", "Asia/Tokyo").strip()

if not TOKEN:
    print("❌ エラー: DISCORD_TOKEN が設定されていません。", file=sys.stderr, flush=True)
    sys.exit(1)

try:
    if not CHANNEL_ID_STR:
        raise ValueError("TARGET_CHANNEL_ID が設定されていません。")
    TARGET_CHANNEL_ID = int(CHANNEL_ID_STR)
    PORT = int(PORT_STR)
    TZ = ZoneInfo(TIMEZONE_NAME)
except Exception as e:
    print(f"❌ バリデーションエラー: {e}", file=sys.stderr, flush=True)
    sys.exit(1)


# ==========================================
# 2. コマンド・スケジュール設定
# ==========================================
COMMANDS_QUEUE = [
    {
        "bot_id": 761562078095867916,
        "name": "up",
        "command_id": "1363739182672904354",
        "version": "1464492483328081983",
    },
    {
        "bot_id": 903541413298450462,
        "name": "up",
        "command_id": "935190259111706754",
        "version": "1051208009747021914",
    },
    {
        "bot_id": 981314695543783484,
        "name": "up",
        "command_id": "1135405664852783157",
        "version": "1436546810205442153",
    },
    {
        "bot_id": 302050872383242240,
        "name": "bump",
        "command_id": "947088344167366698",
        "version": "1537286355519021118",
    },
]

bot = discord.Client()
ready_event = asyncio.Event()
background_tasks: set[asyncio.Task] = set()


def track_task(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    background_tasks.add(task)
    task.add_done_callback(background_tasks.discard)
    return task


@bot.event
async def on_connect():
    print("🔌 [イベント] Gateway 接続 (on_connect)", flush=True)


@bot.event
async def on_disconnect():
    print("⚠️ [イベント] Gateway 切断 (on_disconnect)", flush=True)


@bot.event
async def on_resumed():
    print("🔄 [イベント] セッション復帰 (on_resumed)", flush=True)


@bot.event
async def on_ready():
    print(f"✅ ログイン完了: {bot.user}", flush=True)
    ready_event.set()


@bot.event
async def on_error(event_method, *args, **kwargs):
    print(f"🛑 [イベント例外] {event_method}", file=sys.stderr, flush=True)
    traceback.print_exc(file=sys.stderr)


def build_window_for_date(base_date: datetime.date) -> tuple[datetime.datetime, datetime.datetime]:
    """指定日の稼働ウィンドウ (start_dt, end_dt) を返す。
    start_dt: 06:00〜06:59 のランダム時刻
    end_dt:   当日 22:00 〜 翌日 01:30 のランダム時刻
    """
    start_offset_sec = random.randint(0, 60 * 60 - 1)
    start_dt = datetime.datetime.combine(base_date, datetime.time(6, 0), tzinfo=TZ) + datetime.timedelta(
        seconds=start_offset_sec
    )

    # 22:00 (0分) から翌日 01:30 (210分) までのランダムな終了時刻
    end_offset_min = random.randint(0, 3 * 60 + 30)
    end_dt = datetime.datetime.combine(base_date, datetime.time(22, 0), tzinfo=TZ) + datetime.timedelta(
        minutes=end_offset_min
    )
    return start_dt, end_dt


def get_active_or_next_window(now: datetime.datetime) -> tuple[datetime.datetime, datetime.datetime]:
    """現在時刻に対して有効な稼働ウィンドウ（または次回ウィンドウ）を返す。"""
    today = now.date()
    yesterday = today - datetime.timedelta(days=1)

    # 前日開始のウィンドウがまだ終わっていない（深夜0:00〜1:30台）ケースを考慮
    prev_start, prev_end = build_window_for_date(yesterday)
    if prev_start <= now < prev_end:
        return prev_start, prev_end

    today_start, today_end = build_window_for_date(today)
    if now < today_end:
        return today_start, today_end

    tomorrow = today + datetime.timedelta(days=1)
    return build_window_for_date(tomorrow)


async def execute_slash_command(channel, cmd_info):
    if SlashCommandClass is None:
        raise RuntimeError("SlashCommand クラスが利用できないため送信をスキップしました。")

    bot_id = cmd_info["bot_id"]
    cmd_name = cmd_info["name"]
    cmd_id = cmd_info["command_id"]
    cmd_version = cmd_info["version"]

    payload = {
        "id": str(cmd_id),
        "application_id": str(bot_id),
        "version": str(cmd_version),
        "name": cmd_name,
        "description": "Auto generated mobile command syntax",
        "type": 1,
        "options": [],
        "dm_permission": True,
        "contexts": [0, 1, 2],
    }

    target_command = SlashCommandClass(state=bot._connection, data=payload)
    print(f"🎯 [ビルド成功] /{cmd_name} (Bot: {bot_id}, ID: {cmd_id})", flush=True)

    try:
        res = await target_command(channel)
        print(f"✨ [送信成功ログ] /{cmd_name} (Bot: {bot_id}) 応答: {res}", flush=True)
    except discord.errors.InvalidData as e:
        print(f"⚠️ [応答タイムアウト警告] /{cmd_name} (Bot: {bot_id}): {e}", flush=True)
    except discord.errors.HTTPException as http_err:
        print(f"🛑 [HTTPエラー] /{cmd_name} (Bot: {bot_id}): {http_err}", file=sys.stderr, flush=True)


async def run_single_command_loop(channel, cmd_info):
    bot_id = cmd_info["bot_id"]
    cmd_name = cmd_info["name"]

    # 1回目: 起動直後に即時実行
    print(f"🚀 [初回即時実行] Bot: {bot_id} /{cmd_name}", flush=True)
    await execute_slash_command(channel, cmd_info)

    # 2回目以降: 毎日 6:00〜7:00 開始 / 22:00〜翌 1:30 終了のウィンドウで運用
    while True:
        now = datetime.datetime.now(TZ)
        start_dt, end_dt = get_active_or_next_window(now)

        if now < start_dt:
            sleep_sec = (start_dt - now).total_seconds()
            print(
                f"⏳ [開始待ち] Bot: {bot_id} /{cmd_name} 開始={start_dt.isoformat()} "
                f"終了={end_dt.isoformat()} ({sleep_sec:.1f}s)",
                flush=True,
            )
            await asyncio.sleep(sleep_sec)

        print(
            f"🟢 [稼働中] Bot: {bot_id} /{cmd_name} 終了予定={end_dt.isoformat()}",
            flush=True,
        )

        while True:
            now = datetime.datetime.now(TZ)
            if now >= end_dt:
                print(f"🌙 [終了時刻到達] Bot: {bot_id} /{cmd_name} 本日の稼働を終了します。", flush=True)
                break

            interval_sec = random.uniform(60.0 * 60.0 * 1.0, 60.0 * 60.0 * 3.5)
            next_dt = now + datetime.timedelta(seconds=interval_sec)
            if next_dt >= end_dt:
                remain_sec = max(0.0, (end_dt - now).total_seconds())
                print(
                    f"⏳ [終了まで待機] Bot: {bot_id} /{cmd_name} 次回間隔が終了時刻を超えるため {remain_sec:.1f}s 待機",
                    flush=True,
                )
                await asyncio.sleep(remain_sec)
                break

            print(
                f"⏳ [間隔待機] Bot: {bot_id} /{cmd_name} {interval_sec / 3600:.2f}時間後 (次回={next_dt.isoformat()})",
                flush=True,
            )
            await asyncio.sleep(interval_sec)
            await execute_slash_command(channel, cmd_info)


async def startup_automation_task():
    print("⏳ [自動タスク] Discord ログイン完了を待機中...", flush=True)
    try:
        await asyncio.wait_for(ready_event.wait(), timeout=60.0)
    except asyncio.TimeoutError:
        print(
            "⚠️ [自動タスク] 60秒以内に on_ready が来ませんでした。トークン・認証・ネットワークを確認してください。",
            file=sys.stderr,
            flush=True,
        )
        return

    await asyncio.sleep(5.0)

    try:
        channel = await bot.fetch_channel(TARGET_CHANNEL_ID)
        print(f"📂 [ターゲット特定] #{getattr(channel, 'name', '不明')} (ID: {channel.id})", flush=True)
    except Exception as e:
        print(f"🛑 [自動タスク・エラー] チャンネル取得に失敗: {e}", file=sys.stderr, flush=True)
        traceback.print_exc(file=sys.stderr)
        return

    for cmd_info in COMMANDS_QUEUE:
        track_task(run_single_command_loop(channel, cmd_info))

    if background_tasks:
        await asyncio.gather(*list(background_tasks), return_exceptions=True)


async def cancel_background_tasks():
    if not background_tasks:
        return
    tasks = list(background_tasks)
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


# ==========================================
# 3. Webサーバーとメインルーチン
# ==========================================
async def handle_health_check(request):
    return web.Response(text="Bot is running smoothly", status=200)


async def main():
    app = web.Application()
    app.router.add_get("/", handle_health_check)

    runner = web.AppRunner(app)
    await runner.setup()

    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    print(f"🌐 ヘルスチェックサーバー起動 (Port: {PORT}, TZ: {TIMEZONE_NAME})", flush=True)

    bot_task = asyncio.create_task(bot.start(TOKEN))
    startup_task = asyncio.create_task(startup_automation_task())

    try:
        done, pending = await asyncio.wait(
            {bot_task, startup_task},
            return_when=asyncio.FIRST_EXCEPTION,
        )
        for task in done:
            exc = task.exception()
            if exc is not None:
                print(f"🛑 [タスク異常終了] {exc}", file=sys.stderr, flush=True)
                raise exc

        await asyncio.gather(*pending, return_exceptions=True)
    finally:
        await cancel_background_tasks()
        for t in (bot_task, startup_task):
            if not t.done():
                t.cancel()
        await asyncio.gather(bot_task, startup_task, return_exceptions=True)
        if not bot.is_closed():
            await bot.close()
        await runner.cleanup()
        print("🧹 リソースをクリーンアップして終了しました。", flush=True)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("プログラムが手動で終了されました。", flush=True)
    except Exception as main_err:
        print(f"🛑 [最上位クラッシュ] {main_err}", file=sys.stderr, flush=True)
        traceback.print_exc(file=sys.stderr)
        sys.exit(1)
