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
# 0. モンキーパッチ（完全互換プロキシ・アプローチ）
# ==========================================
# なぜ: 前回の直接書き換えが機能しなかった原因は、Discord から渡される data が
# 純粋な dict 型ではなく、Protobuf 等の特殊な辞書ライクオブジェクトであったため、
# isinstance(data, dict) をすり抜けてパッチが適用されていなかったからです。
# 
# 解決策として、組み込みの dict を継承した完全互換プロキシクラスを定義します。
# これにより、ライブラリ側が isinstance(data, dict) で型検査を行っても True を返し、
# かつ .get() が呼ばれた際には確実に None を 空リスト [] に置換してクラッシュを防御します。

class FullyPatchedDict(dict):
    """
    元のデータがどんなオブジェクトであっても、dict としての振る舞いを完全にシミュレートし、
    特定のキーに対して NoneType クラッシュを絶対に発生させない最強のプロキシクラス。
    """
    def __init__(self, original_data):
        super().__init__()
        # 属性アクセスの無限ループを防ぐため、__dict__ に直接格納
        self.__dict__['_original_data'] = original_data
        
        # 辞書としての最小限の整合性を保つため、元が辞書なら中身を同期
        if isinstance(original_data, dict):
            self.update(original_data)

    def get(self, key, default=None):
        """ .get() 呼び出しを横取りし、対象キーが None の場合は空リストを返す """
        try:
            val = self._original_data.get(key, default)
        except AttributeError:
            val = getattr(self._original_data, key, default)
        
        if key in ('pending_payments', 'presences', 'merged_members', 'merged_presences', 'guilds', 'voice_states'):
            if val is None:
                return []
        return val

    def __getitem__(self, item):
        """ ブラケットアクセス [item] に対するエラーハンドリングとクレンジング """
        try:
            val = self._original_data[item]
        except Exception:
            val = getattr(self._original_data, item, None)
            
        if item in ('pending_payments', 'presences', 'merged_members', 'merged_presences', 'guilds', 'voice_states'):
            if val is None:
                return []
        return val

    def __setitem__(self, key, value):
        try:
            self._original_data[key] = value
        except Exception:
            setattr(self._original_data, key, value)
        super().__setitem__(key, value)

    def __getattr__(self, name):
        """ 存在しない属性へのアクセスをすべて元のオブジェクトに委譲 """
        return getattr(self._original_data, name)

    def __setattr__(self, name, value):
        if name == '_original_data':
            self.__dict__['_original_data'] = value
        else:
            setattr(self._original_data, name, value)

    def __contains__(self, item):
        try:
            return item in self._original_data
        except Exception:
            return hasattr(self._original_data, item)


original_parse_ready_supplemental = discord.state.ConnectionState.parse_ready_supplemental

def patched_parse_ready_supplemental(self, data):
    """
    data を辞書互換プロキシで包み、元のパース関数を一切壊さずに安全に完遂させるパッチ。
    """
    if data is not None:
        target_keys = ['pending_payments', 'presences', 'merged_members', 'merged_presences', 'guilds', 'voice_states']
        
        # 1. もし純粋な辞書型、または辞書のサブクラスであれば直接書き換え
        if isinstance(data, dict):
            for key in target_keys:
                try:
                    if data.get(key) is None:
                        data[key] = []
                except Exception:
                    pass
        
        # 2. 辞書型でない（Protobuf等）可能性、または書き換え漏れを防ぐため、一律で dict サブクラスプロキシでラッピング
        try:
            data = FullyPatchedDict(data)
        except Exception as e:
            print(f"⚠️ [パッチ警告] プロキシラッピングに失敗しました: {e}", file=sys.stderr, flush=True)

    # 完全に安全化されたオブジェクトを元の処理へ渡す
    return original_parse_ready_supplemental(self, data)

# ライブラリのクラスへパッチを上書き適用
discord.state.ConnectionState.parse_ready_supplemental = patched_parse_ready_supplemental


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
# 3. ボットクライアントの初期化とタスク管理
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

        # 初回実行
        await target_command.send(channel=channel)
        print(f"成功: '/{cmd_name}' (Bot: {bot_id}) を実行しました。", flush=True)
        
        # 定期実行ループ
        while True:
            yuragi = random.uniform(1.0, 3.0)
            total_delay = base_delay + yuragi
            
            print(f"⏳ 次の実行まで合計 {total_delay:.2f} 秒待機します（固定: {base_delay}秒 + ゆらぎ: {yuragi:.2f}秒）", flush=True)
            await asyncio.sleep(total_delay)
            
            await target_command.send(channel=channel)
            print(f"成功: '/{cmd_name}' (Bot: {bot_id}) をループ実行しました。", flush=True)
        
    except discord.Forbidden:
        print(f"エラー: Bot({bot_id}) のコマンドを実行する権限がありません。チャンネルの権限を確認してください。", file=sys.stderr, flush=True)
    except discord.HTTPException as http_err:
        print(f"Discord APIエラーが発生しました (Bot: {bot_id}): {http_err}", file=sys.stderr, flush=True)
    except Exception as e:
        print(f"タスク内で予期せぬエラーが発生しました ({cmd_name}): {e}", file=sys.stderr, flush=True)


@bot.event
async def on_ready():
    """
    ログイン完了イベント。すべての自動送信コマンドをバックグラウンドで並行稼働させます。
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
    """ Renderの生存監視(Health Check)に応答するためのエンドポイント """
    return web.Response(text="Bot is running smoothly", status=200)

async def main():
    """ WebサーバーとDiscord Botを並行稼働させる主処理 """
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
