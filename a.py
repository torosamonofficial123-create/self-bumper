import os
import sys
import asyncio
import random
import traceback
from dotenv import load_dotenv
import discord
import discord.state  # モンキーパッチのために内部状態管理モジュールをインポート
from aiohttp import web

# ==========================================
# 0. ゲートウェイデータ偽装用プロキシクラス ＆ モンキーパッチ
# ==========================================
# 前回のログから、単に TypeError をキャッチして処理を終了（return）させると、
# ライブラリ内部の初期化シーケンス（オンライン状態への移行処理など）が途中で切断され、
# Botがゾンビ状態になり on_ready が永遠に呼ばれないことが判明しました。
#
# 原因は Discord から送られてくる Protobuf または辞書データ内の 'pending_payments' が 
# null (None) になっていることです。元の関数を無傷で最後まで完遂させるため、
# データを動的に監視・修正するプロキシクラスを挟み込み、on_ready を確実に発火させます。

class GatewayDataProxy:
    """
    Discordゲートウェイから渡される不完全なデータオブジェクトを安全にラップし、
    特定のキーが None を返して内部ループクラッシュを起こすのを防ぐプロキシクラス。
    """
    def __init__(self, original_data):
        self._original_data = original_data

    def get(self, key, default=None):
        """
        ライブラリ内部で data.get('pending_payments', []) が呼ばれた際に、
        値が None であれば空のリスト [] を返して TypeError を絶対に回避する。
        """
        try:
            val = self._original_data.get(key, default)
        except AttributeError:
            # 元データが辞書ではなくオブジェクトだった場合のフォールバック
            val = getattr(self._original_data, key, default)
        
        # 🚨 クラッシュの原因となる主要なキーが None だった場合は空リストを返す
        if key in ('pending_payments', 'presences', 'merged_members', 'merged_presences'):
            if val is None:
                return []
        return val

    def __getattr__(self, name):
        """ get 以外のすべての属性アクセス・メソッド呼び出しを元のデータオブジェクトに委譲する """
        return getattr(self._original_data, name)

    def __getitem__(self, item):
        """ 辞書形式のブラケットアクセス [item] が行われた場合のエラーハンドリングとクレンジング """
        try:
            val = self._original_data[item]
        except (TypeError, KeyError, AttributeError):
            val = None
        
        if item in ('pending_payments', 'presences', 'merged_members', 'merged_presences') and val is None:
            return []
        return val

    def __contains__(self, item):
        """ 'key in data' 構文の評価を安全に委譲する """
        try:
            return item in self._original_data
        except TypeError:
            return hasattr(self._original_data, item)


# 元のパース関数を退避
original_parse_ready_supplemental = discord.state.ConnectionState.parse_ready_supplemental

def patched_parse_ready_supplemental(self, data):
    """
    元の関数のロジックを一切スキップすることなく、引数のデータのみを安全なプロキシで包んで
    実行させることで、内部エラーを根絶しつつ正常なログイン完了シーケンスを維持するパッチ。
    """
    if data is not None:
        try:
            # データを安全な偽装プロキシでラッピング
            data = GatewayDataProxy(data)
        except Exception as e:
            print(f"⚠️ [パッチ警告] データのプロキシ化に失敗しました: {e}", file=sys.stderr, flush=True)
    
    # 偽装したデータを渡し、元のパース処理を最後まで完全に走らせる（これにより on_ready が発火する）
    return original_parse_ready_supplemental(self, data)

# モンキーパッチをライブラリのクラスへ適用
discord.state.ConnectionState.parse_ready_supplemental = patched_parse_ready_supplemental


# ==========================================
# 1. 環境変数の読み込みと入力バリデーション
# ==========================================
load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
CHANNEL_ID_STR = os.getenv("TARGET_CHANNEL_ID")
PORT_STR = os.getenv("PORT", "8080")

if not TOKEN:
    print("エラー: Renderの環境変数(Environment)に 'DISCORD_TOKEN' が設定されていません。", file=sys.stderr, flush=True)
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
    {
        "bot_id": 761562078095867916,
        "name": "up",
        "interval": 7200
    },
    {
        "bot_id": 903541413298450462,
        "name": "up",
        "interval": 3600
    },
    {
        "bot_id": 981314695543783484,
        "name": "up",
        "interval": 3600
    },
    {
        "bot_id": 302050872383242240,
        "name": "bump",
        "interval": 7200
    }
]

# ==========================================
# 3. ボットクライアントの初期化
# ==========================================
bot = discord.Client()

async def run_single_command_loop(channel, cmd_info):
    """
    特定のBotのコマンドを、ランダムなゆらぎを挟みながら独立して実行する並列タスク。
    """
    bot_id = cmd_info["bot_id"]
    cmd_name = cmd_info["name"]
    base_delay = cmd_info["interval"]

    try:
        print(f"🚀 タスク起動: Bot({bot_id}) の '/{cmd_name}' 監視ループを開始します。", flush=True)
        
        commands_list = await channel.application_commands(bot_id)
        target_command = discord.utils.get(commands_list, name=cmd_name)
        
        if target_command is None:
            print(f"警告: Bot({bot_id}) の '/{cmd_name}' が見つかりません。", file=sys.stderr, flush=True)
            return

        await target_command.send(channel=channel)
        print(f"成功: '/{cmd_name}' (Bot: {bot_id}) を実行しました。", flush=True)
        
        yuragi = random.uniform(1.0, 3.0)
        total_delay = base_delay + yuragi
        
        print(f"⏳ 次の実行まで合計 {total_delay:.2f} 秒待機します（固定: {base_delay}秒 + ゆらぎ: {yuragi:.2f}秒）", flush=True)
        await asyncio.sleep(total_delay)
        
    except discord.Forbidden:
        print(f"エラー: Bot({bot_id}) のコマンドを実行する権限がありません。チャンネルの権限を確認してください。", file=sys.stderr, flush=True)
    except discord.HTTPException as http_err:
        print(f"Discord APIエラーが発生しました (Bot: {bot_id}): {http_err}", file=sys.stderr, flush=True)
    except Exception as e:
        print(f"タスク内で予期せぬエラーが発生しました ({cmd_name}): {e}", file=sys.stderr, flush=True)

@bot.event
async def on_ready():
    """
    パッチ適用により正常に呼び出されるログイン完了イベント。
    すべての自動送信コマンドをバックグラウンドタスクとして非同期並行稼働させます。
    """
    print(f"✅ ログイン完了確認: {bot.user} として正常に接続されました！", flush=True)
    
    channel = bot.get_channel(TARGET_CHANNEL_ID)
    if channel is None:
        print(f"エラー: チャンネルID {TARGET_CHANNEL_ID} が見つかりません。Botがサーバーに参加しているか確認してください。", file=sys.stderr, flush=True)
        return

    print("🔄 自動送信タスクのスケジュールを開始します...", flush=True)
    for cmd_info in COMMANDS_QUEUE:
        asyncio.create_task(run_single_command_loop(channel, cmd_info))

    print("📢 すべての非同期タスクがバックグラウンドで正常に稼働を開始しました。", flush=True)

# ==========================================
# 4. Webサーバーの設定とメインルーチン
# ==========================================
async def handle_health_check(request):
    """ Renderのサービス生存監視(Health Check)に応答するためのエンドポイント """
    return web.Response(text="Bot is running smoothly", status=200)

async def main():
    """ Webサーバーの起動とDiscord Botの常時接続を同一イベントループ上で安全に並行管理する主処理 """
    app = web.Application()
    app.router.add_get("/", handle_health_check)
    
    runner = web.AppRunner(app)
    await runner.setup()
    
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    
    try:
        print(f"🌐 接続待ち受けを開始します (Port: {PORT})", flush=True)
        await site.start()
        await bot.start(TOKEN)
    except discord.LoginFailure:
        print("エラー: Discordトークンが無効です。環境変数を確認してください。", file=sys.stderr, flush=True)
    except Exception as e:
        print(f"メインループ内で致命的なエラーが発生しました: {e}", file=sys.stderr, flush=True)
        traceback.print_exc(file=sys.stderr)
    finally:
        await runner.cleanup()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("プログラムが手動で終了されました。", flush=True)
