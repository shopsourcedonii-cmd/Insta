import os
import asyncio
import logging
import re
import json
import random
import time
import sys
from typing import Optional, Dict, List, Any
from datetime import datetime

# کتابخانه‌های مورد نیاز
import instaloader
import yt_dlp
import aiohttp
from aiohttp import ClientSession, ClientTimeout

# تلاش برای import instagrapi
try:
    from instagrapi import Client
    from instagrapi.exceptions import LoginRequired, ClientError
    INSTAGRAPI_AVAILABLE = True
except ImportError:
    INSTAGRAPI_AVAILABLE = False
    Client = None

# ================== تنظیمات ==================
TELEGRAM_BOT_TOKEN = "7880725906:AAGl6SkuoxNeUDsjSW-fcOaxW3RpmJmpGrg"  # توکن ربات خود را وارد کنید
ADMIN_USER_IDS = [5914346958]  # آیدی عددی ادمین را وارد کنید
TELEGRAM_API_URL = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"
POLLING_TIMEOUT = 30  # ثانیه
MAX_UPDATE_ID = 0  # برای پیگیری آخرین آپدیت

# ================== لاگینگ ==================
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# ================== کلاس دانلودر اینستاگرام ==================
class ProfessionalInstagramDownloader:
    def __init__(self):
        self.setup_directories()
        self.is_logged_in = False
        self.is_instagrapi_logged_in = False
        self.ig_client = None
        self.aiohttp_session = None

        # راه‌اندازی instaloader
        self.IL = instaloader.Instaloader(
            download_pictures=True,
            download_videos=True,
            download_video_thumbnails=False,
            save_metadata=True,
            compress_json=False,
            quiet=False,
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )

        # تنظیمات ضد تشخیص
        self.IL.delay = random.uniform(3, 8)
        self.IL.sleep = True
        self.IL.request_timeout = 60
        self.IL.max_connection_attempts = 3

        # راه‌اندازی yt-dlp
        self.ytdlp_opts = {
            'outtmpl': 'downloads/%(uploader)s/%(title).100s.%(ext)s',
            'quiet': False,
            'no_warnings': False,
            'extract_flat': False,
            'sleep_interval': random.randint(2, 5),
            'max_sleep_interval': 10,
        }

        if not INSTAGRAPI_AVAILABLE:
            logger.warning("⚠️ کتابخانه instagrapi نصب نیست. برای نصب: pip install instagrapi")

    def setup_directories(self):
        directories = [
            'downloads/posts',
            'downloads/stories',
            'downloads/highlights',
            'downloads/profile',
            'downloads/igtv',
            'downloads/reels',
            'downloads/info',
            'temp',
            'session'
        ]
        for directory in directories:
            os.makedirs(directory, exist_ok=True)

    async def get_aiohttp_session(self):
        if self.aiohttp_session is None or self.aiohttp_session.closed:
            self.aiohttp_session = aiohttp.ClientSession()
        return self.aiohttp_session

    async def close_aiohttp_session(self):
        if self.aiohttp_session and not self.aiohttp_session.closed:
            await self.aiohttp_session.close()

    # ========== لاگین ==========
    def login(self, username: str = None, password: str = None) -> bool:
        session_file = "session/instagram_session"
        try:
            if os.path.exists(session_file):
                self.IL.load_session_from_file(username=None, filename=session_file)
                self.is_logged_in = True
                logger.info("✅ با session ذخیره شده (instaloader) لاگین شد")
                return True
        except Exception as e:
            logger.warning(f"⚠️ خطا در بارگذاری session instaloader: {e}")

        if not username or not password:
            return False

        try:
            self.IL.login(username, password)
            self.IL.save_session_to_file(filename=session_file)
            self.is_logged_in = True
            logger.info("✅ لاگین موفقیت‌آمیز با instaloader")
            return True
        except Exception as e:
            logger.error(f"❌ خطا در لاگین با instaloader: {e}")
            self.is_logged_in = False
            return False

    def login_instagrapi(self, username: str = None, password: str = None) -> bool:
        if not INSTAGRAPI_AVAILABLE:
            logger.error("❌ instagrapi نصب نیست")
            return False

        session_file = "session/instagrapi_session.json"
        try:
            self.ig_client = Client()
            if os.path.exists(session_file):
                self.ig_client.load_settings(session_file)
                self.ig_client.get_timeline_feed()
                self.is_instagrapi_logged_in = True
                logger.info("✅ با session ذخیره شده (instagrapi) لاگین شد")
                return True
        except Exception as e:
            logger.warning(f"⚠️ خطا در بارگذاری session instagrapi: {e}")

        if not username or not password:
            return False

        try:
            self.ig_client = Client()
            self.ig_client.login(username, password)
            self.ig_client.dump_settings(session_file)
            self.is_instagrapi_logged_in = True
            logger.info("✅ لاگین موفقیت‌آمیز با instagrapi")
            return True
        except Exception as e:
            logger.error(f"❌ خطا در لاگین با instagrapi: {e}")
            self.is_instagrapi_logged_in = False
            return False

    # ========== کمکی ==========
    def random_delay(self, min_delay=2, max_delay=6):
        time.sleep(random.uniform(min_delay, max_delay))

    def extract_shortcode(self, url: str) -> Optional[str]:
        patterns = [
            r'instagram\.com/p/([^/?]+)',
            r'instagram\.com/reel/([^/?]+)',
            r'instagram\.com/stories/([^/]+)/(\d+)',
            r'instagram\.com/tv/([^/?]+)'
        ]
        for pattern in patterns:
            match = re.search(pattern, url)
            if match:
                return match.group(1) if 'stories' not in pattern else f"{match.group(1)}_{match.group(2)}"
        return None

    # ========== دانلود فایل با aiohttp و نمایش پیشرفت ==========
    async def download_file_with_progress(self, url: str, output_path: str) -> bool:
        try:
            session = await self.get_aiohttp_session()
            async with session.get(url) as response:
                response.raise_for_status()
                total_size = int(response.headers.get('content-length', 0))
                downloaded = 0
                with open(output_path, 'wb') as f:
                    async for chunk in response.content.iter_chunked(4 * 1024 * 1024):  # 4MB
                        if chunk:
                            f.write(chunk)
                            downloaded += len(chunk)
                            if total_size:
                                percent = int(downloaded * 100 / total_size)
                                sys.stdout.write(f"\r📥 {os.path.basename(output_path)}: {percent}%")
                                sys.stdout.flush()
                print()
                logger.info(f"✅ فایل {output_path} دانلود شد")
                return True
        except Exception as e:
            logger.error(f"❌ خطا در دانلود با aiohttp: {e}")
            return False

    # ========== دریافت اطلاعات پروفایل ==========
    def get_profile_info(self, username: str) -> Optional[Dict]:
        try:
            self.random_delay()
            if self.is_instagrapi_logged_in and INSTAGRAPI_AVAILABLE:
                try:
                    user_id = self.ig_client.user_id_from_username(username)
                    user_info = self.ig_client.user_info(user_id)
                    profile_info = {
                        'username': user_info.username,
                        'user_id': user_info.pk,
                        'full_name': user_info.full_name,
                        'followers': user_info.follower_count,
                        'following': user_info.following_count,
                        'posts_count': user_info.media_count,
                        'bio': user_info.biography,
                        'external_url': user_info.external_url,
                        'is_private': user_info.is_private,
                        'is_verified': user_info.is_verified,
                        'profile_pic_url': user_info.profile_pic_url_hd,
                        'igtv_count': user_info.total_igtv_videos,
                        'scraped_at': datetime.now().isoformat()
                    }
                    self.save_json(profile_info, f"downloads/info/{username}_profile.json")
                    return profile_info
                except Exception as e:
                    logger.warning(f"⚠️ instagrapi خطا داد، استفاده از instaloader: {e}")

            profile = instaloader.Profile.from_username(self.IL.context, username)
            profile_info = {
                'username': profile.username,
                'user_id': profile.userid,
                'full_name': profile.full_name,
                'followers': profile.followers,
                'following': profile.followees,
                'posts_count': profile.mediacount,
                'bio': profile.biography,
                'external_url': profile.external_url,
                'is_private': profile.is_private,
                'is_verified': profile.is_verified,
                'profile_pic_url': profile.profile_pic_url,
                'igtv_count': profile.igtvcount,
                'scraped_at': datetime.now().isoformat()
            }
            self.save_json(profile_info, f"downloads/info/{username}_profile.json")
            return profile_info
        except Exception as e:
            logger.error(f"❌ خطا در دریافت اطلاعات پروفایل: {e}")
            return None

    # ========== دانلود عکس پروفایل ==========
    def download_profile_picture(self, username: str) -> Optional[str]:
        """برگرداندن مسیر فایل عکس پروفایل"""
        try:
            self.random_delay()
            if self.is_instagrapi_logged_in and INSTAGRAPI_AVAILABLE:
                try:
                    user_id = self.ig_client.user_id_from_username(username)
                    user_info = self.ig_client.user_info(user_id)
                    pic_url = user_info.profile_pic_url_hd
                    filename = f"downloads/profile/{username}_profile_pic.jpg"
                    # دانلود با requests (sync) زیرا اینجا sync است
                    import requests
                    r = requests.get(pic_url)
                    if r.status_code == 200:
                        with open(filename, 'wb') as f:
                            f.write(r.content)
                        return filename
                except Exception as e:
                    logger.warning(f"⚠️ instagrapi خطا داد: {e}")

            profile = instaloader.Profile.from_username(self.IL.context, username)
            pic_url = profile.profile_pic_url
            filename = f"downloads/profile/{username}_profile_pic.jpg"
            import requests
            r = requests.get(pic_url)
            if r.status_code == 200:
                with open(filename, 'wb') as f:
                    f.write(r.content)
                return filename
            return None
        except Exception as e:
            logger.error(f"❌ خطا در دانلود عکس پروفایل: {e}")
            return None

    # ========== دانلود استوری ==========
    def download_stories(self, username: str) -> List[Dict]:
        if not self.is_instagrapi_logged_in and not self.is_logged_in:
            logger.warning("برای دانلود استوری نیاز به لاگین است")
            return []

        downloaded = []
        # اولویت با instagrapi
        if self.is_instagrapi_logged_in and INSTAGRAPI_AVAILABLE:
            try:
                user_id = self.ig_client.user_id_from_username(username)
                stories = self.ig_client.user_stories(user_id)
                if not stories:
                    return downloaded
                target_dir = f"downloads/stories/{username}"
                os.makedirs(target_dir, exist_ok=True)
                for story in stories:
                    if story.media_type == 1:  # عکس
                        path = self.ig_client.story_download(story.pk, folder=target_dir)
                    else:  # ویدیو
                        path = self.ig_client.story_download(story.pk, folder=target_dir)
                    info = {
                        'id': story.pk,
                        'username': username,
                        'is_video': story.media_type == 2,
                        'taken_at': story.taken_at.isoformat(),
                        'local_path': path
                    }
                    self.save_json(info, f"{target_dir}/{story.pk}_info.json")
                    downloaded.append(info)
                return downloaded
            except Exception as e:
                logger.error(f"instagrapi error: {e}")
                # fallback به instaloader

        if self.is_logged_in:
            try:
                profile = instaloader.Profile.from_username(self.IL.context, username)
                stories_iter = self.IL.get_stories([profile.userid])
                target_dir = f"downloads/stories/{username}"
                os.makedirs(target_dir, exist_ok=True)
                for story_bundle in stories_iter:
                    for item in story_bundle.get_items():
                        self.IL.download_storyitem(item, target=target_dir)
                        info = {
                            'id': item.mediaid,
                            'username': username,
                            'is_video': item.is_video,
                            'timestamp': item.date_utc.isoformat(),
                            'local_path': os.path.join(target_dir, f"{item.mediaid}.mp4" if item.is_video else f"{item.mediaid}.jpg")
                        }
                        self.save_json(info, f"{target_dir}/{item.mediaid}_info.json")
                        downloaded.append(info)
                return downloaded
            except Exception as e:
                logger.error(f"instaloader error: {e}")
        return downloaded

    # ========== دانلود هایلایت ==========
    def download_highlights(self, username: str) -> List[Dict]:
        if not self.is_instagrapi_logged_in and not self.is_logged_in:
            logger.warning("برای دانلود هایلایت نیاز به لاگین است")
            return []

        downloaded = []
        if self.is_instagrapi_logged_in and INSTAGRAPI_AVAILABLE:
            try:
                user_id = self.ig_client.user_id_from_username(username)
                highlights = self.ig_client.user_highlights(user_id)
                if not highlights:
                    return downloaded
                for highlight in highlights:
                    target_dir = f"downloads/highlights/{username}/{highlight.title}"
                    os.makedirs(target_dir, exist_ok=True)
                    items = self.ig_client.highlight_medias(highlight.pk)
                    for item in items:
                        if item.media_type == 1:
                            path = self.ig_client.photo_download(item.pk, folder=target_dir)
                        else:
                            path = self.ig_client.video_download(item.pk, folder=target_dir)
                        info = {
                            'id': item.pk,
                            'highlight_title': highlight.title,
                            'is_video': item.media_type == 2,
                            'taken_at': item.taken_at.isoformat(),
                            'local_path': path
                        }
                        self.save_json(info, f"{target_dir}/{item.pk}_info.json")
                        downloaded.append(info)
                return downloaded
            except Exception as e:
                logger.error(f"instagrapi error: {e}")

        if self.is_logged_in:
            try:
                profile = instaloader.Profile.from_username(self.IL.context, username)
                highlights = self.IL.get_highlights(profile)
                for highlight in highlights:
                    target_dir = f"downloads/highlights/{username}/{highlight.title}"
                    os.makedirs(target_dir, exist_ok=True)
                    for item in highlight.get_items():
                        self.IL.download_storyitem(item, target=target_dir)
                        info = {
                            'id': item.mediaid,
                            'highlight_title': highlight.title,
                            'is_video': item.is_video,
                            'timestamp': item.date_utc.isoformat(),
                            'local_path': os.path.join(target_dir, f"{item.mediaid}.mp4" if item.is_video else f"{item.mediaid}.jpg")
                        }
                        self.save_json(info, f"{target_dir}/{item.mediaid}_info.json")
                        downloaded.append(info)
                return downloaded
            except Exception as e:
                logger.error(f"instaloader error: {e}")
        return downloaded

    # ========== دریافت اطلاعات پست (بدون دانلود فایل) ==========
    def get_post_info(self, url: str) -> Optional[Dict]:
        """برگرداندن اطلاعات پست شامل shortcode, username, caption, likes, comments, timestamp, و لیست فایل‌ها با لینک مستقیم"""
        try:
            shortcode = self.extract_shortcode(url)
            if not shortcode:
                return None
            self.random_delay()

            # اول instagrapi
            if self.is_instagrapi_logged_in and INSTAGRAPI_AVAILABLE:
                try:
                    media_pk = self.ig_client.media_pk_from_url(url)
                    media_info = self.ig_client.media_info(media_pk)
                    files = []
                    if media_info.media_type == 8:  # آلبوم
                        for res in media_info.resources:
                            files.append({
                                'type': 'photo' if res.media_type == 1 else 'video',
                                'url': res.thumbnail_url if res.media_type == 1 else res.video_url,
                                'pk': res.pk
                            })
                    elif media_info.media_type == 2:  # ویدیو
                        files.append({'type': 'video', 'url': media_info.video_url, 'pk': media_pk})
                    else:
                        files.append({'type': 'photo', 'url': media_info.thumbnail_url, 'pk': media_pk})

                    post_info = {
                        'shortcode': shortcode,
                        'username': media_info.user.username,
                        'caption': media_info.caption_text,
                        'likes': media_info.like_count,
                        'comments': media_info.comment_count,
                        'timestamp': media_info.taken_at.isoformat(),
                        'url': url,
                        'files': files,
                        'method': 'instagrapi'
                    }
                    return post_info
                except Exception as e:
                    logger.warning(f"instagrapi error in get_post_info: {e}")

            # instaloader
            try:
                post = instaloader.Post.from_shortcode(self.IL.context, shortcode)
                files = []
                if post.mediacount > 1:
                    # آلبوم
                    for node in post.get_sidecar_nodes():
                        files.append({
                            'type': 'video' if node.is_video else 'photo',
                            'url': node.video_url if node.is_video else node.display_url,
                            'shortcode': node.shortcode
                        })
                else:
                    if post.is_video:
                        files.append({'type': 'video', 'url': post.video_url, 'shortcode': shortcode})
                    else:
                        files.append({'type': 'photo', 'url': post.url, 'shortcode': shortcode})

                post_info = {
                    'shortcode': shortcode,
                    'username': post.owner_username,
                    'caption': post.caption,
                    'likes': post.likes,
                    'comments': post.comments,
                    'timestamp': post.date_utc.isoformat(),
                    'url': url,
                    'files': files,
                    'method': 'instaloader'
                }
                return post_info
            except Exception as e:
                logger.warning(f"instaloader error in get_post_info: {e}")

            # yt-dlp (آخرین گزینه)
            try:
                with yt_dlp.YoutubeDL({'quiet': True, 'extract_flat': True}) as ydl:
                    info = ydl.extract_info(url, download=False)
                    files = []
                    if 'entries' in info:
                        for entry in info['entries']:
                            files.append({'type': 'video', 'url': entry['url'], 'title': entry.get('title')})
                    else:
                        files.append({'type': 'video', 'url': info['url'], 'title': info.get('title')})
                    post_info = {
                        'shortcode': shortcode,
                        'username': info.get('uploader', 'unknown'),
                        'caption': info.get('description', ''),
                        'likes': 0,
                        'comments': 0,
                        'timestamp': info.get('upload_date', ''),
                        'url': url,
                        'files': files,
                        'method': 'yt-dlp'
                    }
                    return post_info
            except Exception as e:
                logger.error(f"yt-dlp error: {e}")
                return None

        except Exception as e:
            logger.error(f"get_post_info error: {e}")
            return None

    # ========== ذخیره JSON ==========
    def save_json(self, data: Dict, filename: str):
        try:
            with open(filename, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"❌ خطا در ذخیره JSON: {e}")

# ================== ربات تلگرام با aiohttp ==================
class InstagramBot:
    def __init__(self, token: str, admin_ids: List[int]):
        self.token = token
        self.api_url = f"https://api.telegram.org/bot{token}"
        self.admin_ids = admin_ids
        self.downloader = ProfessionalInstagramDownloader()
        self.offset = 0  # برای long polling
        self.user_sessions = {}  # برای ذخیره مراحل لاگین هر کاربر

    async def send_message(self, chat_id: int, text: str, parse_mode: str = None):
        """ارسال پیام متنی"""
        url = f"{self.api_url}/sendMessage"
        payload = {'chat_id': chat_id, 'text': text}
        if parse_mode:
            payload['parse_mode'] = parse_mode
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json=payload) as resp:
                return await resp.json()

    async def send_photo(self, chat_id: int, photo_path: str, caption: str = None):
        """ارسال عکس"""
        url = f"{self.api_url}/sendPhoto"
        data = aiohttp.FormData()
        data.add_field('chat_id', str(chat_id))
        if caption:
            data.add_field('caption', caption)
        data.add_field('photo', open(photo_path, 'rb'), filename=os.path.basename(photo_path))
        async with aiohttp.ClientSession() as session:
            async with session.post(url, data=data) as resp:
                return await resp.json()

    async def send_video(self, chat_id: int, video_path: str, caption: str = None):
        """ارسال ویدیو"""
        url = f"{self.api_url}/sendVideo"
        data = aiohttp.FormData()
        data.add_field('chat_id', str(chat_id))
        if caption:
            data.add_field('caption', caption)
        data.add_field('video', open(video_path, 'rb'), filename=os.path.basename(video_path))
        async with aiohttp.ClientSession() as session:
            async with session.post(url, data=data) as resp:
                return await resp.json()

    async def send_chat_action(self, chat_id: int, action: str):
        """ارسال وضعیت تایپ (برای نمایش در حال دانلود)"""
        url = f"{self.api_url}/sendChatAction"
        payload = {'chat_id': chat_id, 'action': action}
        async with aiohttp.ClientSession() as session:
            await session.post(url, json=payload)

    def is_admin(self, user_id: int) -> bool:
        return user_id in self.admin_ids

    async def handle_command(self, update: Dict):
        """پردازش دستورات"""
        message = update.get('message')
        if not message:
            return
        chat_id = message['chat']['id']
        user_id = message['from']['id']
        text = message.get('text', '').strip()

        if text.startswith('/start'):
            await self.send_message(chat_id,
                "🤖 ربات دانلودر اینستاگرام\n\n"
                "دستورات:\n"
                "/profile [username یا لینک] - اطلاعات پروفایل\n"
                "/profilepic [username] - دریافت عکس پروفایل\n"
                "/download [لینک پست] - دانلود پست (عکس/ویدیو/آلبوم)\n"
                "/stories [username] - دانلود استوری‌ها (نیاز به لاگین)\n"
                "/highlights [username] - دانلود هایلایت‌ها (نیاز به لاگین)\n"
                "/login_instaloader - لاگین با instaloader (فقط ادمین)\n"
                "/login_instagrapi - لاگین با instagrapi (فقط ادمین)\n"
                "/logout - خروج از حساب (فقط ادمین)"
            )

        elif text.startswith('/profile'):
            parts = text.split(maxsplit=1)
            if len(parts) < 2:
                await self.send_message(chat_id, "❌ لطفاً نام کاربری یا لینک پروفایل را وارد کنید.\nمثال: /profile therock")
                return
            input_text = parts[1]
            match = re.search(r'instagram\.com/([^/?]+)', input_text)
            username = match.group(1) if match else input_text
            username = username.strip('/')

            await self.send_message(chat_id, f"🔍 در حال دریافت اطلاعات @{username} ...")
            try:
                profile_info = await asyncio.to_thread(self.downloader.get_profile_info, username)
                if profile_info:
                    text = (
                        f"👤 *اطلاعات پروفایل @{profile_info['username']}*\n"
                        f"📛 نام کامل: {profile_info['full_name']}\n"
                        f"📊 فالوور: {profile_info['followers']:,}\n"
                        f"👥 فالوینگ: {profile_info['following']:,}\n"
                        f"📸 تعداد پست: {profile_info['posts_count']}\n"
                        f"🔒 خصوصی: {'✅' if profile_info['is_private'] else '❌'}\n"
                        f"✔️ تأیید شده: {'✅' if profile_info['is_verified'] else '❌'}\n"
                        f"📝 بیو: {profile_info['bio'][:200]}{'...' if len(profile_info['bio']) > 200 else ''}"
                    )
                    await self.send_message(chat_id, text, parse_mode='Markdown')
                    # ارسال عکس پروفایل
                    pic_path = await asyncio.to_thread(self.downloader.download_profile_picture, username)
                    if pic_path and os.path.exists(pic_path):
                        await self.send_photo(chat_id, pic_path)
                else:
                    await self.send_message(chat_id, "❌ خطا در دریافت اطلاعات. ممکن است نام کاربری اشتباه باشد.")
            except Exception as e:
                logger.exception("خطا در /profile")
                await self.send_message(chat_id, f"❌ خطا: {str(e)}")

        elif text.startswith('/profilepic'):
            parts = text.split(maxsplit=1)
            if len(parts) < 2:
                await self.send_message(chat_id, "❌ لطفاً نام کاربری را وارد کنید.\nمثال: /profilepic therock")
                return
            username = parts[1].strip()
            await self.send_message(chat_id, f"🖼️ در حال دانلود عکس پروفایل @{username} ...")
            pic_path = await asyncio.to_thread(self.downloader.download_profile_picture, username)
            if pic_path and os.path.exists(pic_path):
                await self.send_photo(chat_id, pic_path)
            else:
                await self.send_message(chat_id, "❌ خطا در دانلود عکس پروفایل.")

        elif text.startswith('/download'):
            parts = text.split(maxsplit=1)
            if len(parts) < 2:
                await self.send_message(chat_id, "❌ لطفاً لینک پست را وارد کنید.\nمثال: /download https://www.instagram.com/p/Cxyz/")
                return
            url = parts[1].strip()
            await self.send_message(chat_id, "⏬ در حال دریافت اطلاعات پست...")
            try:
                post_info = await asyncio.to_thread(self.downloader.get_post_info, url)
                if not post_info or not post_info.get('files'):
                    await self.send_message(chat_id, "❌ اطلاعات پست یافت نشد.")
                    return

                # دانلود فایل‌ها با aiohttp
                files_to_send = []
                for idx, file_info in enumerate(post_info['files']):
                    file_url = file_info['url']
                    ext = 'mp4' if file_info['type'] == 'video' else 'jpg'
                    filename = f"downloads/posts/{post_info['shortcode']}_{idx}.{ext}"
                    os.makedirs(os.path.dirname(filename), exist_ok=True)
                    await self.send_message(chat_id, f"📥 در حال دانلود فایل {idx+1} از {len(post_info['files'])}...")
                    success = await self.downloader.download_file_with_progress(file_url, filename)
                    if success:
                        files_to_send.append((filename, file_info['type']))
                    else:
                        await self.send_message(chat_id, f"⚠️ خطا در دانلود فایل {idx+1}.")

                if not files_to_send:
                    await self.send_message(chat_id, "❌ هیچ فایلی دانلود نشد.")
                    return

                # ارسال فایل‌ها به کاربر
                for file_path, file_type in files_to_send:
                    file_size = os.path.getsize(file_path)
                    if file_size > 50 * 1024 * 1024:
                        await self.send_message(chat_id, f"⚠️ فایل {os.path.basename(file_path)} بزرگتر از 50MB است و قابل ارسال نیست.")
                        continue
                    if file_type == 'video':
                        await self.send_video(chat_id, file_path)
                    else:
                        await self.send_photo(chat_id, file_path)
                    await asyncio.sleep(0.5)

                # ذخیره متادیتا
                info_path = f"downloads/posts/{post_info['shortcode']}_info.json"
                self.downloader.save_json(post_info, info_path)
                await self.send_message(chat_id, "✅ دانلود کامل شد.")

            except Exception as e:
                logger.exception("خطا در download")
                await self.send_message(chat_id, f"❌ خطا: {str(e)}")

        elif text.startswith('/stories'):
            if not self.downloader.is_instagrapi_logged_in and not self.downloader.is_logged_in:
                await self.send_message(chat_id, "❌ برای دانلود استوری نیاز به لاگین است. ابتدا با /login_instagrapi لاگین کنید.")
                return
            parts = text.split(maxsplit=1)
            if len(parts) < 2:
                await self.send_message(chat_id, "❌ لطفاً نام کاربری را وارد کنید.\nمثال: /stories therock")
                return
            username = parts[1].strip()
            await self.send_message(chat_id, f"📖 در حال دانلود استوری‌های @{username} ...")
            try:
                stories_list = await asyncio.to_thread(self.downloader.download_stories, username)
                if not stories_list:
                    await self.send_message(chat_id, "📭 هیچ استوری فعالی یافت نشد.")
                    return
                await self.send_message(chat_id, f"✅ {len(stories_list)} استوری دانلود شد. در حال ارسال...")
                for story in stories_list:
                    path = story['local_path']
                    if not os.path.exists(path):
                        continue
                    file_size = os.path.getsize(path)
                    if file_size > 50 * 1024 * 1024:
                        await self.send_message(chat_id, f"⚠️ استوری {story['id']} بزرگتر از 50MB است.")
                        continue
                    if story['is_video']:
                        await self.send_video(chat_id, path)
                    else:
                        await self.send_photo(chat_id, path)
                    await asyncio.sleep(0.5)
            except Exception as e:
                logger.exception("خطا در stories")
                await self.send_message(chat_id, f"❌ خطا: {str(e)}")

        elif text.startswith('/highlights'):
            if not self.downloader.is_instagrapi_logged_in and not self.downloader.is_logged_in:
                await self.send_message(chat_id, "❌ برای دانلود هایلایت نیاز به لاگین است.")
                return
            parts = text.split(maxsplit=1)
            if len(parts) < 2:
                await self.send_message(chat_id, "❌ لطفاً نام کاربری را وارد کنید.\nمثال: /highlights therock")
                return
            username = parts[1].strip()
            await self.send_message(chat_id, f"⭐ در حال دانلود هایلایت‌های @{username} ...")
            try:
                highlights_list = await asyncio.to_thread(self.downloader.download_highlights, username)
                if not highlights_list:
                    await self.send_message(chat_id, "📭 هیچ هایلایتی یافت نشد.")
                    return
                await self.send_message(chat_id, f"✅ {len(highlights_list)} آیتم از هایلایت‌ها دانلود شد. در حال ارسال...")
                for item in highlights_list:
                    path = item['local_path']
                    if not os.path.exists(path):
                        continue
                    file_size = os.path.getsize(path)
                    if file_size > 50 * 1024 * 1024:
                        await self.send_message(chat_id, f"⚠️ فایل {item['id']} بزرگتر از 50MB است.")
                        continue
                    if item['is_video']:
                        await self.send_video(chat_id, path)
                    else:
                        await self.send_photo(chat_id, path)
                    await asyncio.sleep(0.5)
            except Exception as e:
                logger.exception("خطا در highlights")
                await self.send_message(chat_id, f"❌ خطا: {str(e)}")

        elif text.startswith('/login_instaloader'):
            if not self.is_admin(user_id):
                await self.send_message(chat_id, "⛔ شما اجازه استفاده از این دستور را ندارید.")
                return
            self.user_sessions[user_id] = {'step': 'instaloader_username'}
            await self.send_message(chat_id, "👤 لطفاً نام کاربری اینستاگرام را ارسال کنید:")

        elif text.startswith('/login_instagrapi'):
            if not INSTAGRAPI_AVAILABLE:
                await self.send_message(chat_id, "❌ instagrapi نصب نیست. ابتدا نصب کنید.")
                return
            if not self.is_admin(user_id):
                await self.send_message(chat_id, "⛔ شما اجازه استفاده از این دستور را ندارید.")
                return
            self.user_sessions[user_id] = {'step': 'instagrapi_username'}
            await self.send_message(chat_id, "👤 لطفاً نام کاربری اینستاگرام را ارسال کنید:")

        elif text.startswith('/logout'):
            if not self.is_admin(user_id):
                await self.send_message(chat_id, "⛔ شما اجازه استفاده از این دستور را ندارید.")
                return
            try:
                os.remove("session/instagram_session")
            except:
                pass
            try:
                os.remove("session/instagrapi_session.json")
            except:
                pass
            self.downloader.is_logged_in = False
            self.downloader.is_instagrapi_logged_in = False
            self.downloader.IL = instaloader.Instaloader()
            self.downloader.ig_client = None
            await self.send_message(chat_id, "✅ سشن پاک شد و از حساب خارج شدید.")

        else:
            # پیام عادی (برای مراحل لاگین)
            await self.handle_login_step(user_id, chat_id, text)

    async def handle_login_step(self, user_id: int, chat_id: int, text: str):
        """پردازش مراحل لاگین دو مرحله‌ای"""
        session = self.user_sessions.get(user_id)
        if not session:
            return

        step = session.get('step')
        if step == 'instaloader_username':
            self.user_sessions[user_id]['username'] = text
            self.user_sessions[user_id]['step'] = 'instaloader_password'
            await self.send_message(chat_id, "🔒 لطفاً رمز عبور را ارسال کنید:")
        elif step == 'instaloader_password':
            username = session.get('username')
            password = text
            await self.send_message(chat_id, "🔄 در حال لاگین با instaloader...")
            try:
                success = await asyncio.to_thread(self.downloader.login, username, password)
                if success:
                    await self.send_message(chat_id, "✅ لاگین موفق. سشن ذخیره شد.")
                else:
                    await self.send_message(chat_id, "❌ لاگین ناموفق.")
            except Exception as e:
                await self.send_message(chat_id, f"❌ خطا: {str(e)}")
            finally:
                del self.user_sessions[user_id]
        elif step == 'instagrapi_username':
            self.user_sessions[user_id]['username'] = text
            self.user_sessions[user_id]['step'] = 'instagrapi_password'
            await self.send_message(chat_id, "🔒 لطفاً رمز عبور را ارسال کنید:")
        elif step == 'instagrapi_password':
            username = session.get('username')
            password = text
            await self.send_message(chat_id, "🔄 در حال لاگین با instagrapi...")
            try:
                success = await asyncio.to_thread(self.downloader.login_instagrapi, username, password)
                if success:
                    await self.send_message(chat_id, "✅ لاگین موفق. سشن ذخیره شد.")
                else:
                    await self.send_message(chat_id, "❌ لاگین ناموفق.")
            except Exception as e:
                await self.send_message(chat_id, f"❌ خطا: {str(e)}")
            finally:
                del self.user_sessions[user_id]

    async def get_updates(self):
        """دریافت آپدیت‌ها از تلگرام با long polling"""
        url = f"{self.api_url}/getUpdates"
        params = {
            'offset': self.offset,
            'timeout': POLLING_TIMEOUT,
            'allowed_updates': ['message']
        }
        async with aiohttp.ClientSession() as session:
            try:
                async with session.get(url, params=params) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        if data.get('ok'):
                            for update in data.get('result', []):
                                self.offset = update['update_id'] + 1
                                await self.handle_command(update)
            except Exception as e:
                logger.error(f"خطا در getUpdates: {e}")

    async def run(self):
        """حلقه اصلی ربات"""
        logger.info("ربات با aiohttp شروع به کار کرد...")
        # بارگذاری سشن‌ها
        await self.load_sessions()
        while True:
            await self.get_updates()
            await asyncio.sleep(1)  # کمی تاخیر برای جلوگیری از CPU usage بالا

    async def load_sessions(self):
        """بارگذاری سشن‌های ذخیره شده"""
        if os.path.exists("session/instagram_session"):
            try:
                self.downloader.IL.load_session_from_file(None, "session/instagram_session")
                self.downloader.is_logged_in = True
                logger.info("✅ سشن instaloader بارگذاری شد.")
            except Exception as e:
                logger.warning(f"⚠️ خطا در بارگذاری سشن instaloader: {e}")

        if INSTAGRAPI_AVAILABLE and os.path.exists("session/instagrapi_session.json"):
            try:
                self.downloader.ig_client = Client()
                self.downloader.ig_client.load_settings("session/instagrapi_session.json")
                self.downloader.ig_client.get_timeline_feed()
                self.downloader.is_instagrapi_logged_in = True
                logger.info("✅ سشن instagrapi بارگذاری شد.")
            except Exception as e:
                logger.warning(f"⚠️ خطا در بارگذاری سشن instagrapi: {e}")

# ================== اجرای اصلی ==================
async def main():
    bot = InstagramBot(TELEGRAM_BOT_TOKEN, ADMIN_USER_IDS)
    try:
        await bot.run()
    except KeyboardInterrupt:
        logger.info("ربات متوقف شد.")
    finally:
        await bot.downloader.close_aiohttp_session()

if __name__ == "__main__":
    asyncio.run(main())