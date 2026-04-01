import aiosqlite
import asyncio
from datetime import datetime
from typing import Optional, List, Tuple

class Database:
    def __init__(self, db_path: str = "gofur.db"):
        self.db_path = db_path
        self.init_database()
    
    async def init_database(self):
        """Database jadvallarini yaratish"""
        async with aiosqlite.connect(self.db_path) as conn:
            cursor = await conn.cursor()
        
        # Foydalanuvchilar jadvali
        cursor.execute('''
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
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS super_admin (
                id INTEGER PRIMARY KEY,
                password_hash TEXT,
                owner_id INTEGER UNIQUE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Adminlar jadvali
        cursor.execute('''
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
        cursor.execute('''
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
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS rate_limit (
                user_id INTEGER,
                action TEXT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(user_id)
            )
        ''')
        
        # Super admin parolini o'rnatish (bir martalik)
        cursor.execute("SELECT COUNT(*) FROM super_admin")
        if cursor.fetchone()[0] == 0:
            import hashlib
            password_hash = hashlib.sha256("M2011".encode()).hexdigest()
            cursor.execute('''
                INSERT INTO super_admin (password_hash, owner_id) VALUES (?, ?)
            ''', (password_hash, None))  # owner_id keyin o'rnatiladi
        
        conn.commit()
        conn.close()
    
    async def add_user(self, user_id: int, username: str = None, first_name: str = None, 
                      last_name: str = None, referrer_id: int = None) -> bool:
        """Yangi foydalanuvchi qo'shish"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            # Referral kod generatsiyasi
            referral_code = f"REF_{user_id}"
            
            cursor.execute('''
                INSERT OR IGNORE INTO users 
                (user_id, username, first_name, last_name, referral_code, referrer_id)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (user_id, username, first_name, last_name, referral_code, referrer_id))
            
            # Agar referral mavjud bo'lsa, referrerga ball qo'shish
            if referrer_id:
                cursor.execute('''
                    UPDATE users SET promo_points = promo_points + 1 
                    WHERE user_id = ?
                ''', (referrer_id,))
            
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"Error adding user: {e}")
            return False
    
    async def get_user(self, user_id: int) -> Optional[dict]:
        """Foydalanuvchi ma'lumotlarini olish"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('SELECT * FROM users WHERE user_id = ?', (user_id,))
        row = cursor.fetchone()
        
        if row:
            columns = [description[0] for description in cursor.description]
            return dict(zip(columns, row))
        
        conn.close()
        return None
    
    async def update_bulldrop_username(self, user_id: int, username: str) -> bool:
        """Bulldrop username ni yangilash"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute('''
                UPDATE users SET bulldrop_username = ? WHERE user_id = ?
            ''', (username, user_id))
            
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"Error updating username: {e}")
            return False
    
    async def create_promo_request(self, user_id: int, points: int, bulldrop_username: str) -> int:
        """Promo so'rovi yaratish"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT INTO promo_requests (user_id, points_requested, bulldrop_username)
            VALUES (?, ?, ?)
        ''', (user_id, points, bulldrop_username))
        
        request_id = cursor.lastrowid
        conn.commit()
        conn.close()
        return request_id
    
    async def get_pending_requests(self) -> List[dict]:
        """Kutilayotgan so'rovlarni olish"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT pr.*, u.username, u.first_name, u.bulldrop_username
            FROM promo_requests pr
            JOIN users u ON pr.user_id = u.user_id
            WHERE pr.status = 'pending'
            ORDER BY pr.created_at ASC
        ''')
        
        rows = cursor.fetchall()
        columns = [description[0] for description in cursor.description]
        
        result = []
        for row in rows:
            result.append(dict(zip(columns, row)))
        
        conn.close()
        return result
    
    async def approve_request(self, request_id: int, admin_id: int, promo_code: str) -> bool:
        """So'rovni tasdiqlash"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            # So'rovni yangilash
            cursor.execute('''
                UPDATE promo_requests 
                SET status = 'approved', admin_id = ?, promo_code = ?, processed_at = CURRENT_TIMESTAMP
                WHERE id = ?
            ''', (admin_id, promo_code, request_id))
            
            # Foydalanuvchidan ballarni ayrish
            cursor.execute('''
                UPDATE users SET promo_points = promo_points - (
                    SELECT points_requested FROM promo_requests WHERE id = ?
                ) WHERE user_id = (
                    SELECT user_id FROM promo_requests WHERE id = ?
                )
            ''', (request_id, request_id))
            
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"Error approving request: {e}")
            return False
    
    async def reject_request(self, request_id: int, admin_id: int) -> bool:
        """So'rovni rad etish"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute('''
                UPDATE promo_requests 
                SET status = 'rejected', admin_id = ?, processed_at = CURRENT_TIMESTAMP
                WHERE id = ?
            ''', (admin_id, request_id))
            
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"Error rejecting request: {e}")
            return False
    
    async def get_user_stats(self, user_id: int) -> dict:
        """Foydalanuvchi statistikasini olish"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        # Umumiy referral soni
        cursor.execute('''
            SELECT COUNT(*) FROM users WHERE referrer_id = ?
        ''', (user_id,))
        referrals_count = cursor.fetchone()[0]
        
        # Foydalanuvchi ma'lumotlari
        user = await self.get_user(user_id)
        
        conn.close()
        
        return {
            'promo_points': user['promo_points'],
            'referrals_count': referrals_count,
            'bulldrop_username': user['bulldrop_username']
        }
    
    async def is_admin(self, user_id: int) -> bool:
        """Foydalanuvchi admin yoki yo'qligini tekshirish"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('SELECT 1 FROM admins WHERE user_id = ?', (user_id,))
        result = cursor.fetchone()
        
        conn.close()
        return result is not None
    
    async def is_super_admin(self, user_id: int) -> bool:
        """Foydalanuvchi super admin yoki yo'qligini tekshirish"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('SELECT owner_id FROM super_admin WHERE owner_id = ?', (user_id,))
        result = cursor.fetchone()
        
        conn.close()
        return result is not None
    
    async def set_super_admin(self, user_id: int, password: str) -> bool:
        """Super admin o'rnatish"""
        try:
            import hashlib
            password_hash = hashlib.sha256(password.encode()).hexdigest()
            
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute('''
                UPDATE super_admin SET owner_id = ?, password_hash = ?
                WHERE password_hash = ?
            ''', (user_id, password_hash, password_hash))
            
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"Error setting super admin: {e}")
            return False
    
    async def add_admin(self, user_id: int, added_by: int) -> bool:
        """Yangi admin qo'shish"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute('''
                INSERT OR IGNORE INTO admins (user_id, added_by) VALUES (?, ?)
            ''', (user_id, added_by))
            
            # Foydalanuvchini admin qilish
            cursor.execute('''
                UPDATE users SET is_admin = 1 WHERE user_id = ?
            ''', (user_id,))
            
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"Error adding admin: {e}")
            return False
    
    async def remove_admin(self, user_id: int) -> bool:
        """Adminni o'chirish"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute('DELETE FROM admins WHERE user_id = ?', (user_id,))
            
            # Foydalanuvchini oddiy foydalanuvchi qilish
            cursor.execute('''
                UPDATE users SET is_admin = 0 WHERE user_id = ?
            ''', (user_id,))
            
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"Error removing admin: {e}")
            return False
    
    async def get_all_admins(self) -> List[dict]:
        """Barcha adminlarni olish"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT a.admin_id, a.user_id, a.added_by, a.created_at, 
                   u.username, u.first_name, u.last_name
            FROM admins a
            JOIN users u ON a.user_id = u.user_id
            ORDER BY a.created_at DESC
        ''')
        
        rows = cursor.fetchall()
        columns = [description[0] for description in cursor.description]
        
        result = []
        for row in rows:
            result.append(dict(zip(columns, row)))
        
        conn.close()
        return result
    
    async def get_all_users(self, offset: int = 0, limit: int = 10) -> List[dict]:
        """Barcha foydalanuvchilarni olish (pagination bilan)"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT user_id, username, first_name, last_name, promo_points, 
                   bulldrop_username, created_at
            FROM users
            ORDER BY created_at DESC
            LIMIT ? OFFSET ?
        ''', (limit, offset))
        
        rows = cursor.fetchall()
        columns = [description[0] for description in cursor.description]
        
        result = []
        for row in rows:
            result.append(dict(zip(columns, row)))
        
        conn.close()
        return result
    
    async def get_total_stats(self) -> dict:
        """Umumiy statistikani olish"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        # Jami foydalanuvchilar
        cursor.execute('SELECT COUNT(*) FROM users')
        total_users = cursor.fetchone()[0]
        
        # Jami ballar
        cursor.execute('SELECT SUM(promo_points) FROM users')
        total_points = cursor.fetchone()[0] or 0
        
        # O'rtacha referral
        cursor.execute('''
            SELECT AVG(referral_count) FROM (
                SELECT COUNT(*) as referral_count 
                FROM users 
                WHERE referrer_id IS NOT NULL 
                GROUP BY referrer_id
            )
        ''')
        avg_referrals = cursor.fetchone()[0] or 0
        
        conn.close()
        
        return {
            'total_users': total_users,
            'total_points': total_points,
            'avg_referrals': round(avg_referrals, 2)
        }
    
    async def check_rate_limit(self, user_id: int, action: str = "referral_link", limit: int = 5, timeframe_minutes: int = 1) -> bool:
        """Rate limiting tekshiruvi"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        # Vaqt chegarasini hisoblash
        from datetime import datetime, timedelta
        time_threshold = datetime.now() - timedelta(minutes=timeframe_minutes)
        time_str = time_threshold.strftime('%Y-%m-%d %H:%M:%S')
        
        # Berilgan vaqtda amallar sonini hisoblash
        cursor.execute('''
            SELECT COUNT(*) FROM rate_limit 
            WHERE user_id = ? AND action = ? AND timestamp > ?
        ''', (user_id, action, time_str))
        
        count = cursor.fetchone()[0]
        conn.close()
        
        # Limitdan o'tmasa, yangi yozuv qo'shish
        if count < limit:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO rate_limit (user_id, action) VALUES (?, ?)
            ''', (user_id, action))
            conn.commit()
            conn.close()
            return True
        
        return False
    
    async def ban_user(self, user_id: int) -> bool:
        """Foydalanuvchini bloklash"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute('''
                UPDATE users SET is_banned = 1 WHERE user_id = ?
            ''', (user_id,))
            
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"Error banning user: {e}")
            return False
    
    async def unban_user(self, user_id: int) -> bool:
        """Foydalanuvchini blokdan chiqarish"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute('''
                UPDATE users SET is_banned = 0 WHERE user_id = ?
            ''', (user_id,))
            
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"Error unbanning user: {e}")
            return False
    
    async def is_user_banned(self, user_id: int) -> bool:
        """Foydalanuvchi bloklanganmi tekshirish"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('SELECT is_banned FROM users WHERE user_id = ?', (user_id,))
        result = cursor.fetchone()
        
        conn.close()
        return result and result[0] == 1
    
    async def add_points_manually(self, user_id: int, points: int) -> bool:
        """Foydalanuvchiga qo'lda ball qo'shish"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute('''
                UPDATE users SET promo_points = promo_points + ? WHERE user_id = ?
            ''', (points, user_id))
            
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"Error adding points: {e}")
            return False
    
    async def remove_points_manually(self, user_id: int, points: int) -> bool:
        """Foydalanuvchidan qo'lda ball olib tashlash"""
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute('''
                UPDATE users SET promo_points = MAX(0, promo_points - ?) WHERE user_id = ?
            ''', (points, user_id))
            
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"Error removing points: {e}")
            return False
