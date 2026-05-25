import os
import sys
import asyncio
import random
import traceback
from dotenv import load_dotenv
import discord
import discord.state
from aiohttp import web

# ==========================================
# 0. モンキーパッチ（メソッドの完全置換アプローチ）
# ==========================================
def completely_replaced_parse_ready_supplemental(self, data):
    """ 元の関数のクラッシュを回避するために安全な空のデータで初期化する置換関数 """
    self.pending_payments = {}
    if not hasattr(self, '_presences'):
        self._presences = {}
    return None

discord.state.ConnectionState.parse_ready_supplemental = completely_replaced_parse_ready_supplemental


# ==========================================
# 1. 環境変数の読み込みと入力バリデーション
# ==========================================
load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
CHANNEL_ID_STR = os.getenv("TARGET_CHANNEL_ID")
PORT_STR = os.getenv("PORT", "10000")

if not TOKEN:
    print("エラー: Renderの環境変数に 'DISCORD_TOKEN' が設定されていません。", file=sys.stderr, flush=True)
    sys.exit(1)

try:
    if not CHANNEL_ID_STR:
        raise ValueError("TARGET_CHANNEL_ID が設定されていません。")
    TARGET_CHANNEL_ID = int(CHANNEL_ID_STR)
    PORT = int(PORT_STR)
except ValueError as e:
    print(f"入力バリデーションエラー: 設定値の指定が不正です。{e}", file=sys.stderr, flush=True)
    sys.exit(1)


# ==========================================
# 2. 複数コマンドの設定（データモデル）
# ==========================================
COMMANDS_QUEUE = [
    {"bot_id": 761562078095867916, "name": "up", "interval": 7200},
    {"bot_id": 903541413298450462, "name": "up", "interval": 3600},
    {"bot_id": 981314695543783484, "name": "up", "interval": 3600},
    {"bot_id": 302050872383242240, "name": "bump", "interval": 7200}
]


# ==========================================
# 3. ボットクライアントの初期化とタスク管理
# ==========================================
bot = discord.Client()

async def run_single_command_loop(channel, cmd_info):
    """
    コマンドの検索、検知、送信プロセスを完全に可視化した実行ループ。
    なぜ: コマンドが実行されない原因（見つからないのか、送信で弾かれているのか）を
    特定するために、あらゆるフェーズで詳細な状況ログを出力します。
    """
    bot_id = cmd_info["bot_id"]
    cmd_name = cmd_info["name"]
    base_delay = cmd_info["interval"]

    try:
        print(f"🔎 [検索開始] Bot ID: {bot_id} の '/{cmd_name}' コマンドを探索中...", flush=True)
        
        # ネットワークの衝突を防ぐための分散ウェイト
        await asyncio.sleep(1.5)
        
        # APIから対象Botのコマンド一覧をフェッチ
        commands_list = await channel.application_commands(bot_id)
        
        # なぜ: コマンドが1つも見つからない場合、Botがサーバーに不在か、スラッシュコマンドを提供していません
        if not commands_list:
            print(f"❌ [探索失敗] Bot ID: {bot_id} からコマンドを1つも取得できませんでした。（Botがサーバーに存在するか、該当チャンネルでのスラッシュコマンド権限があるか確認してください）", file=sys.stderr, flush=True)
            return

        # デバッグ用: 発見したコマンドの名前をすべてログに出力して可視化
        found_names = [getattr(c, 'name', 'unknown') for c in commands_list]
        print(f"📋 [情報] Bot ID: {bot_id} で発見した全コマンド: {found_names}", flush=True)

        target_command = discord.utils.get(commands_list, name=cmd_name)
        
        if target_command is None:
            print(f"❌ [探索失敗] Bot ID: {bot_id} のコマンドリスト内に、指定された名前 '/{cmd_name}' が存在しません。", file=sys.stderr, flush=True)
            return

        print(f"🎯 [探索成功] コマンド捕捉完了: Bot ID: {bot_id} -> '/{cmd_name}' (ID: {getattr(target_command, 'id', 'N/A')})", flush=True)

        # --- 初回送信フェーズ ---
        print(f"⚡ [送信直前] チャンネル(ID: {channel.id}) へ '/{cmd_name}' (Bot: {bot_id}) を送信します...", flush=True)
        res = await target_command.send(channel=channel)
        print(f"✨ [送信完了確認] '/{cmd_name}' (Bot: {bot_id}) の初回送信メソッドが正常に通過しました。応答オブジェクト: {res}", flush=True)
        
        # --- 定期ループフェーズ ---
        while True:
            yuragi = random.uniform(5.0, 15.0)
            total_delay = base_delay + yuragi
            
            print(f"⏳ [待機スケジュール] 次の送信まで {total_delay:.2f} 秒待機します (Bot: {bot_id}, コマンド: /{cmd_name})", flush=True)
            await asyncio.sleep(total_delay)
            
            print(f"⚡ [定期送信直前] '/{cmd_name}' (Bot: {bot_id}) を送信します...", flush=True)
            res = await target_command.send(channel=channel)
            print(f"🔥 [定期送信完了確認] '/{cmd_name}' (Bot: {bot_id}) のループ送信メソッドが正常に通過しました。応答オブジェクト: {res}", flush=True)
        
    except discord.Forbidden as e:
        print(f"🛑 [エラー: Forbidden] Bot ID: {bot_id} のコマンドを実行する権限がアカウントにありません。チャンネル設定や権限ロール（「アプリコマンドの使用」等）を確認してください。詳細: {e}", file=sys.stderr, flush=True)
    except discord.HTTPException as http_err:
        print(f"💥 [エラー: HTTPException] Discord APIとの通信でエラーが発生しました (Bot: {bot_id}). ステータス: {getattr(http_err, 'status', '不明')}, コード: {getattr(http_err, 'code', '不明')}, メッセージ: {http_err}", file=sys.stderr, flush=True)
    except Exception as e:
        print(f"🚨 [エラー: 予期せぬ例外] タスク内でエラーが発生しました (Bot: {bot_id}, コマンド: /{cmd_name}): {e}", file=sys.stderr, flush=True)
        traceback.print_exc(file=sys.stderr)


@bot.event
async def on_ready():
    """ ログイン完了イベント。 """
    print(f"✅ ログイン完了確認: {bot.user} として正常に接続されました！", flush=True)
    
    print(f"⏳ 内部キャッシュとセッションの完全同期のため、5秒間待機します...", flush=True)
    await asyncio.sleep(5.0)
    
    channel = bot.get_channel(TARGET_CHANNEL_ID)
    if channel is None:
        print(f"🔍 [キャッシュミス] チャンネルID {TARGET_CHANNEL_ID} がメモリにありません。APIから直接取得を試みます...", flush=True)
        try:
            channel = await bot.fetch_channel(TARGET_CHANNEL_ID)
        except Exception as e:
            print(f"🛑 [致命的エラー] チャンネル情報の取得に完全に失敗しました。IDが正しいか、アカウントがそのサーバーに参加しているか確認してください: {e}", file=sys.stderr, flush=True)
            return

    print(f"📂 [ターゲット特定] 配信先チャンネル名: #{getattr(channel, 'name', '不明')} (ID: {channel.id})", flush=True)
    print("🔄 各コマンドのタスク監視ループを順次スケジュールします...", flush=True)
    
    for cmd_info in COMMANDS_QUEUE:
        asyncio.create_task(run_single_command_loop(channel, cmd_info))

    print("📢 すべての並行監視タスクがバックグラウンドに登録されました。", flush=True)


# ==========================================
# 4. Webサーバーの設定とメインルーチン
# ==========================================
async def handle_health_check(request):
    return web.Response(text="Bot is running smoothly", status=200)

async def main():
    app = web.Application()
    app.router.add_get("/", handle_health_check)
    
    runner = web.AppRunner(app)
    await runner.setup()
    
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    
    print(f"🌐 接続待ち受けを開始します (Port: {PORT})", flush=True)
    await site.start()
    print("📢 Webサーバーが正常にポートを開放しました。ヘルスチェック準備完了。", flush=True)

    try:
        await asyncio.gather(
            bot.start(TOKEN),
            asyncio.Event().wait()
        )
    except discord.LoginFailure:
        print("エラー: Discordトークンが無効です。環境変数を確認してください。", file=sys.stderr, flush=True)
    except Exception as e:
        print(f"メインループ内で致命的なエラーが発生しました: {e}", flush=True)
        traceback.print_exc(file=sys.stderr)
    finally:
        await runner.cleanup()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("プログラムが手動で終了されました。", flush=True)
