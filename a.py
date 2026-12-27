import os
import sys
import asyncio
import random
import datetime
import traceback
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
    print(f"⚠️ [互換性警告] discord.commands.SlashCommand が見つかりません（通常discord.py等の可能性）: {e}", file=sys.stderr, flush=True)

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
SCHEDULE_MODE = os.getenv("SCHEDULE_MODE", "daily_window").strip().lower()  # "daily_window" | "interval"

if SCHEDULE_MODE not in {"daily_window", "interval"}:
    print(f"❌ バリデーションエラー: 不正な SCHEDULE_MODE='{SCHEDULE_MODE}'", file=sys.stderr, flush=True)
    sys.exit(1)

if not TOKEN:
    print("❌ エラー: DISCORD_TOKEN が設定されていません。", file=sys.stderr, flush=True)
    sys.exit(1)

try:
    if not CHANNEL_ID_STR:
        raise ValueError("TARGET_CHANNEL_ID が設定されていません。")
    TARGET_CHANNEL_ID = int(CHANNEL_ID_STR)
    PORT = int(PORT_STR)
except ValueError as e:
    print(f"❌ バリデーションエラー: {e}", file=sys.stderr, flush=True)
    sys.exit(1)


# ==========================================
# 2. コマンド・スケジュール設定
# ==========================================
START_HOUR = 6  # UTC (JST 15:00)
END_HOUR = 7    # UTC (JST 16:00 未満まで)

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
async def on_ready():
    print(f"✅ ログイン完了: {bot.user}", flush=True)
    ready_event.set()


def calc_next_run_time(now: datetime.datetime) -> datetime.datetime:
    total_minutes = random.randint(START_HOUR * 60, END_HOUR * 60 - 1)
    hour, minute = divmod(total_minutes, 60)
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= now:
        candidate += datetime.timedelta(days=1)
    return candidate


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

    while True:
        if SCHEDULE_MODE == "daily_window":
            now = datetime.datetime.now(datetime.timezone.utc)
            next_run_time = calc_next_run_time(now)
            sleep_sec = max(0.0, (next_run_time - now).total_seconds())
            print(f"⏳ [日次枠待機] Bot: {bot_id} /{cmd_name} 次回={next_run_time.isoformat()} ({sleep_sec:.1f}s)", flush=True)
            await asyncio.sleep(sleep_sec)
            await execute_slash_command(channel, cmd_info)
        else:
            yuragi = random.uniform(60.0 * 60.0 * 1.0, 60.0 * 60.0 * 3.5)
            print(f"⏳ [間隔待機] Bot: {bot_id} /{cmd_name} {yuragi / 3600:.2f}時間後に実行", flush=True)
            await asyncio.sleep(yuragi)
            await execute_slash_command(channel, cmd_info)


async def startup_automation_task():
    print("⏳ [自動タスク] Discord ログイン完了を待機中...", flush=True)
    await ready_event.wait()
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

    # ループタスク群が完了またはキャンセルされるまで待機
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
    print(f"🌐 ヘルスチェックサーバー起動 (Port: {PORT}, Mode: {SCHEDULE_MODE})", flush=True)

    bot_task = asyncio.create_task(bot.start(TOKEN))
    startup_task = asyncio.create_task(startup_automation_task())

    try:
        # bot.start() が先に例外終了した場合、startup_task も道連れにして後始末する
        done, pending = await asyncio.wait(
            {bot_task, startup_task},
            return_when=asyncio.FIRST_EXCEPTION,
        )
        for task in done:
            exc = task.exception()
            if exc is not None:
                print(f"🛑 [タスク異常終了] {exc}", file=sys.stderr, flush=True)
                raise exc

        # 正常終了ケース（通常は bot_task が動き続ける）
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
