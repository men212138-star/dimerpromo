import aiosqlite
import asyncio
import hashlib
from datetime import datetime, timedelta
from typing import Optional, List, Dict

class Database:
    def __init__(self, db_path: str = "gofur.db"):
        self.db_path = db_path
        # Database will be initialized when first used
    
    async def _init_database(self):
        """Database jadvallarini yaratish"""
        async with aiosqlite.connect(self.db_path) as conn:
            # Foydalanuvchilar jadvali
            await conn.execute('''
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    first_name TEXT,
                    last_name TEXT,
                    referral_code TEXT UNIQUE,
                    referrer_id INTEGER,
                    promo_points INTEGER DEFAULT 0,
                    bulldrop_username TEXT,
                    is_banned INTEGER DEFAULT 0,
                    is_admin INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (referrer_id) REFERENCES users(user_id)
                )
            ''')
            
            # Super admin
            await conn.execute('''
                CREATE TABLE IF NOT EXISTS super_admin (
                    id INTEGER PRIMARY KEY,
                    password_hash TEXT,
                    owner_id INTEGER UNIQUE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            # Adminlar jadvali
            await conn.execute('''
                CREATE TABLE IF NOT EXISTS admins (
                    admin_id INTEGER PRIMARY KEY,
                    user_id INTEGER UNIQUE,
                    added_by INTEGER,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users(user_id),
                    FOREIGN KEY (added_by) REFERENCES admins(admin_id)
                )
            ''')
            
            # Promo so'rovlari jadvali
            await conn.execute('''
                CREATE TABLE IF NOT EXISTS promo_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    points_requested INTEGER,
                    bulldrop_username TEXT,
                    status TEXT DEFAULT 'pending', -- pending, approved, rejected
                    promo_code TEXT,
                    admin_id INTEGER,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    processed_at TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users(user_id),
                    FOREIGN KEY (admin_id) REFERENCES admins(admin_id)
                )
            ''')
            
            # Rate limiting jadvali
            await conn.execute('''
                CREATE TABLE IF NOT EXISTS rate_limit (
                    user_id INTEGER,
                    action TEXT,
                    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users(user_id)
                )
            ''')
            
            # Majburiy kanallar jadvali
            await conn.execute('''
                CREATE TABLE IF NOT EXISTS mandatory_channels (
                    channel_id INTEGER PRIMARY KEY,
                    title TEXT,
                    url TEXT,
                    is_request_based INTEGER DEFAULT 0,
                    added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            # Zayavka tashlaganlar jadvali
            await conn.execute('''
                CREATE TABLE IF NOT EXISTS join_requests (
                    user_id INTEGER,
                    channel_id INTEGER,
                    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, channel_id)
                )
            ''')
            
            # Super admin parolini o'rnatish (bir martalik)
            async with conn.execute("SELECT COUNT(*) FROM super_admin") as cursor:
                count = await cursor.fetchone()
                if count[0] == 0:
                    password_hash = hashlib.sha256("M2011".encode()).hexdigest()
                    await conn.execute('''
                        INSERT INTO super_admin (password_hash, owner_id) VALUES (?, ?)
                    ''', (password_hash, None))
            
            await conn.commit()
    
    async def add_user(self, user_id: int, username: str = None, first_name: str = None, 
                      last_name: str = None, referrer_id: int = None) -> bool:
        """Yangi foydalanuvchi qo'shish va referral ballar berish"""
        try:
            async with aiosqlite.connect(self.db_path) as conn:
                conn.row_factory = aiosqlite.Row
                # Foydalanuvchi mavjudligini tekshirish
                async with conn.execute('SELECT user_id FROM users WHERE user_id = ?', (user_id,)) as cursor:
                    existing_user = await cursor.fetchone()
                
                if existing_user is None:
                    # Yangi foydalanuvchi
                    referral_code = f"REF_{user_id}"
                    
                    await conn.execute('''
                        INSERT INTO users 
                        (user_id, username, first_name, last_name, referral_code, referrer_id)
                        VALUES (?, ?, ?, ?, ?, ?)
                    ''', (user_id, username, first_name, last_name, referral_code, referrer_id))
                    
                    # Referrerga ball qo'shish (faqat yangi foydalanuvchi uchun)
                    if referrer_id and referrer_id != user_id:
                        await conn.execute('''
                            UPDATE users SET promo_points = promo_points + 1 
                            WHERE user_id = ?
                        ''', (referrer_id,))
                    
                    await conn.commit()
                    return True
                else:
                    # Mavjud foydalanuvchi - faqat ism-sharifini yangilash
                    await conn.execute('''
                        UPDATE users SET username = ?, first_name = ?, last_name = ?
                        WHERE user_id = ?
                    ''', (username, first_name, last_name, user_id))
                    await conn.commit()
                    return False
        except Exception as e:
            print(f"Error in add_user: {e}")
            return False
    
    async def get_user(self, user_id: int) -> Optional[Dict]:
        """Foydalanuvchi ma'lumotlarini olish"""
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute('SELECT * FROM users WHERE user_id = ?', (user_id,)) as cursor:
                row = await cursor.fetchone()
                if row:
                    return dict(row)
                return None
    
    async def update_bulldrop_username(self, user_id: int, username: str) -> bool:
        """Bulldrop username ni yangilash"""
        try:
            async with aiosqlite.connect(self.db_path) as conn:
                await conn.execute('''
                    UPDATE users SET bulldrop_username = ? WHERE user_id = ?
                ''', (username, user_id))
                await conn.commit()
                return True
        except Exception as e:
            print(f"Error updating username: {e}")
            return False
    
    async def create_promo_request(self, user_id: int, points: int, bulldrop_username: str) -> int:
        """Promo so'rovi yaratish"""
        async with aiosqlite.connect(self.db_path) as conn:
            cursor = await conn.execute('''
                INSERT INTO promo_requests (user_id, points_requested, bulldrop_username)
                VALUES (?, ?, ?)
            ''', (user_id, points, bulldrop_username))
            
            await conn.commit()
            return cursor.lastrowid
    
    async def get_pending_requests(self) -> List[Dict]:
        """Kutilayotgan so'rovlarni olish"""
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute('''
                SELECT pr.*, u.username, u.first_name, u.bulldrop_username
                FROM promo_requests pr
                JOIN users u ON pr.user_id = u.user_id
                WHERE pr.status = 'pending'
                ORDER BY pr.created_at ASC
            ''') as cursor:
                rows = await cursor.fetchall()
                return [dict(row) for row in rows]
    
    async def get_user_requests(self, user_id: int) -> List[Dict]:
        """Foydalanuvchining so'rovlarini olish"""
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute('''
                SELECT * FROM promo_requests
                WHERE user_id = ?
                ORDER BY created_at DESC
                LIMIT 20
            ''', (user_id,)) as cursor:
                rows = await cursor.fetchall()
                return [dict(row) for row in rows]
    
    async def approve_request(self, request_id: int, admin_id: int, promo_code: str) -> bool:
        """So'rovni tasdiqlash"""
        try:
            async with aiosqlite.connect(self.db_path) as conn:
                # So'rovni yangilash
                await conn.execute('''
                    UPDATE promo_requests 
                    SET status = 'approved', admin_id = ?, promo_code = ?, processed_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                ''', (admin_id, promo_code, request_id))
                
                # Foydalanuvchidan ballarni ayrish
                await conn.execute('''
                    UPDATE users SET promo_points = promo_points - (
                        SELECT points_requested FROM promo_requests WHERE id = ?
                    ) WHERE user_id = (
                        SELECT user_id FROM promo_requests WHERE id = ?
                    )
                ''', (request_id, request_id))
                
                await conn.commit()
                return True
        except Exception as e:
            print(f"Error approving request: {e}")
            return False
    
    async def reject_request(self, request_id: int, admin_id: int) -> bool:
        """So'rovni rad etish"""
        try:
            async with aiosqlite.connect(self.db_path) as conn:
                await conn.execute('''
                    UPDATE promo_requests 
                    SET status = 'rejected', admin_id = ?, processed_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                ''', (admin_id, request_id))
                
                await conn.commit()
                return True
        except Exception as e:
            print(f"Error rejecting request: {e}")
            return False
    
    async def get_user_stats(self, user_id: int) -> Dict:
        """Foydalanuvchi statistikasini olish"""
        async with aiosqlite.connect(self.db_path) as conn:
            # Umumiy referral soni
            async with conn.execute('''
                SELECT COUNT(*) FROM users WHERE referrer_id = ?
            ''', (user_id,)) as cursor:
                referrals_count = (await cursor.fetchone())[0]
            
            # Foydalanuvchi ma'lumotlari
            user = await self.get_user(user_id)
            
            if user is None:
                return {
                    'promo_points': 0,
                    'referrals_count': 0,
                    'bulldrop_username': None
                }
            
            return {
                'promo_points': user['promo_points'],
                'referrals_count': referrals_count,
                'bulldrop_username': user['bulldrop_username']
            }
    
    async def is_admin(self, user_id: int) -> bool:
        """Foydalanuvchi admin yoki yo'qligini tekshirish"""
        async with aiosqlite.connect(self.db_path) as conn:
            async with conn.execute('SELECT 1 FROM admins WHERE user_id = ?', (user_id,)) as cursor:
                result = await cursor.fetchone()
                return result is not None
    
    async def is_super_admin(self, user_id: int) -> bool:
        """Foydalanuvchi super admin yoki yo'qligini tekshirish"""
        async with aiosqlite.connect(self.db_path) as conn:
            async with conn.execute('SELECT owner_id FROM super_admin WHERE owner_id = ?', (user_id,)) as cursor:
                result = await cursor.fetchone()
                return result is not None
    
    async def set_super_admin(self, user_id: int, password: str) -> bool:
        """Super admin o'rnatish"""
        try:
            password_hash = hashlib.sha256(password.encode()).hexdigest()
            
            async with aiosqlite.connect(self.db_path) as conn:
                await conn.execute('''
                    UPDATE super_admin SET owner_id = ?, password_hash = ?
                    WHERE password_hash = ?
                ''', (user_id, password_hash, password_hash))
                
                await conn.commit()
                return True
        except Exception as e:
            print(f"Error setting super admin: {e}")
            return False
    
    async def add_admin(self, user_id: int, added_by: int) -> bool:
        """Yangi admin qo'shish"""
        try:
            async with aiosqlite.connect(self.db_path) as conn:
                await conn.execute('''
                    INSERT OR IGNORE INTO admins (user_id, added_by) VALUES (?, ?)
                ''', (user_id, added_by))
                
                # Foydalanuvchini admin qilish
                await conn.execute('''
                    UPDATE users SET is_admin = 1 WHERE user_id = ?
                ''', (user_id,))
                
                await conn.commit()
                return True
        except Exception as e:
            print(f"Error adding admin: {e}")
            return False
    
    async def remove_admin(self, user_id: int) -> bool:
        """Adminni o'chirish"""
        try:
            async with aiosqlite.connect(self.db_path) as conn:
                await conn.execute('DELETE FROM admins WHERE user_id = ?', (user_id,))
                
                # Foydalanuvchini oddiy foydalanuvchi qilish
                await conn.execute('''
                    UPDATE users SET is_admin = 0 WHERE user_id = ?
                ''', (user_id,))
                
                await conn.commit()
                return True
        except Exception as e:
            print(f"Error removing admin: {e}")
            return False
    
    async def get_all_admins(self) -> List[Dict]:
        """Barcha adminlarni olish"""
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute('''
                SELECT a.admin_id, a.user_id, a.added_by, a.created_at, 
                       u.username, u.first_name, u.last_name
                FROM admins a
                JOIN users u ON a.user_id = u.user_id
                ORDER BY a.created_at DESC
            ''') as cursor:
                rows = await cursor.fetchall()
                return [dict(row) for row in rows]
    
    async def get_all_users(self, offset: int = 0, limit: int = 10) -> List[Dict]:
        """Barcha foydalanuvchilarni olish (pagination bilan)"""
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute('''
                SELECT user_id, username, first_name, last_name, promo_points, 
                       bulldrop_username, created_at
                FROM users
                ORDER BY created_at DESC
                LIMIT ? OFFSET ?
            ''', (limit, offset)) as cursor:
                rows = await cursor.fetchall()
                return [dict(row) for row in rows]
    
    async def get_total_stats(self) -> Dict:
        """Umumiy statistikani olish"""
        async with aiosqlite.connect(self.db_path) as conn:
            # Jami foydalanuvchilar
            async with conn.execute('SELECT COUNT(*) FROM users') as cursor:
                total_users = (await cursor.fetchone())[0]
            
            # Jami ballar
            async with conn.execute('SELECT SUM(promo_points) FROM users') as cursor:
                row = await cursor.fetchone()
                total_points = row[0] or 0
            
            # O'rtacha referral
            async with conn.execute('''
                SELECT AVG(referral_count) FROM (
                    SELECT COUNT(*) as referral_count 
                    FROM users 
                    WHERE referrer_id IS NOT NULL 
                    GROUP BY referrer_id
                )
            ''') as cursor:
                row = await cursor.fetchone()
                avg_referrals = row[0] or 0
            
            return {
                'total_users': total_users,
                'total_points': total_points,
                'avg_referrals': round(avg_referrals, 2)
            }
    
    async def check_rate_limit(self, user_id: int, action: str = "referral_link", limit: int = 5, timeframe_minutes: int = 1) -> bool:
        """Rate limiting tekshiruvi"""
        async with aiosqlite.connect(self.db_path) as conn:
            # Vaqt chegarasini hisoblash
            time_threshold = datetime.now() - timedelta(minutes=timeframe_minutes)
            time_str = time_threshold.strftime('%Y-%m-%d %H:%M:%S')
            
            # Berilgan vaqtda amallar sonini hisoblash
            async with conn.execute('''
                SELECT COUNT(*) FROM rate_limit 
                WHERE user_id = ? AND action = ? AND timestamp > ?
            ''', (user_id, action, time_str)) as cursor:
                count = (await cursor.fetchone())[0]
            
            # Limitdan o'tmasa, yangi yozuv qo'shish
            if count < limit:
                await conn.execute('''
                    INSERT INTO rate_limit (user_id, action) VALUES (?, ?)
                ''', (user_id, action))
                await conn.commit()
                return True
            
            return False
    
    async def ban_user(self, user_id: int) -> bool:
        """Foydalanuvchini bloklash"""
        try:
            async with aiosqlite.connect(self.db_path) as conn:
                await conn.execute('''
                    UPDATE users SET is_banned = 1 WHERE user_id = ?
                ''', (user_id,))
                await conn.commit()
                return True
        except Exception as e:
            print(f"Error banning user: {e}")
            return False
    
    async def unban_user(self, user_id: int) -> bool:
        """Foydalanuvchini blokdan chiqarish"""
        try:
            async with aiosqlite.connect(self.db_path) as conn:
                await conn.execute('''
                    UPDATE users SET is_banned = 0 WHERE user_id = ?
                ''', (user_id,))
                await conn.commit()
                return True
        except Exception as e:
            print(f"Error unbanning user: {e}")
            return False
    
    async def is_user_banned(self, user_id: int) -> bool:
        """Foydalanuvchi bloklanganmi tekshirish"""
        async with aiosqlite.connect(self.db_path) as conn:
            async with conn.execute('SELECT is_banned FROM users WHERE user_id = ?', (user_id,)) as cursor:
                result = await cursor.fetchone()
                return result and result[0] == 1
    
    async def add_points_manually(self, user_id: int, points: int) -> bool:
        """Foydalanuvchiga qo'lda ball qo'shish"""
        try:
            async with aiosqlite.connect(self.db_path) as conn:
                await conn.execute('''
                    UPDATE users SET promo_points = promo_points + ? WHERE user_id = ?
                ''', (points, user_id))
                await conn.commit()
                return True
        except Exception as e:
            print(f"Error adding points: {e}")
            return False
    
    async def remove_points_manually(self, user_id: int, points: int) -> bool:
        """Foydalanuvchidan qo'lda ball olib tashlash"""
        try:
            async with aiosqlite.connect(self.db_path) as conn:
                await conn.execute('''
                    UPDATE users SET promo_points = MAX(0, promo_points - ?) WHERE user_id = ?
                ''', (points, user_id))
                await conn.commit()
                return True
        except Exception as e:
            print(f"Error removing points: {e}")
            return False

    # ==================== OBUna VA KANALLAR ====================
    
    async def add_mandatory_channel(self, channel_id: int, title: str, url: str, is_request_based: bool = False) -> bool:
        """Majburiy kanal qo'shish"""
        try:
            async with aiosqlite.connect(self.db_path) as conn:
                await conn.execute('''
                    INSERT OR REPLACE INTO mandatory_channels (channel_id, title, url, is_request_based)
                    VALUES (?, ?, ?, ?)
                ''', (channel_id, title, url, 1 if is_request_based else 0))
                await conn.commit()
                return True
        except Exception as e:
            print(f"Error adding mandatory channel: {e}")
            return False
            
    async def remove_mandatory_channel(self, channel_id: int) -> bool:
        """Majburiy kanalni o'chirish"""
        try:
            async with aiosqlite.connect(self.db_path) as conn:
                await conn.execute('DELETE FROM mandatory_channels WHERE channel_id = ?', (channel_id,))
                await conn.commit()
                return True
        except Exception as e:
            print(f"Error removing mandatory channel: {e}")
            return False
            
    async def get_mandatory_channels(self) -> List[Dict]:
        """Barcha majburiy kanallarni olish"""
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute('SELECT * FROM mandatory_channels ORDER BY added_at DESC') as cursor:
                rows = await cursor.fetchall()
                return [dict(row) for row in rows]
                
    async def add_join_request(self, user_id: int, channel_id: int) -> bool:
        """Kanalga qo'shilish so'rovini saqlash"""
        try:
            async with aiosqlite.connect(self.db_path) as conn:
                await conn.execute('''
                    INSERT OR IGNORE INTO join_requests (user_id, channel_id)
                    VALUES (?, ?)
                ''', (user_id, channel_id))
                await conn.commit()
                return True
        except Exception as e:
            print(f"Error adding join request: {e}")
            return False
            
    async def has_join_request(self, user_id: int, channel_id: int) -> bool:
        """Foydalanuvchi do'stlashish (qo'shilish) so'rovi tashlaganligini tekshirish"""
        async with aiosqlite.connect(self.db_path) as conn:
            async with conn.execute('''
                SELECT 1 FROM join_requests WHERE user_id = ? AND channel_id = ?
            ''', (user_id, channel_id)) as cursor:
                result = await cursor.fetchone()
                return result is not None

