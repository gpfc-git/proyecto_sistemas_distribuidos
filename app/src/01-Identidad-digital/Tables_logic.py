import sqlite3
import os
import json
from hashlib import scrypt
import hmac



class UsersTableManager:
    USER_TYPES:list[str] = ["ciudadano", "inspector", "servicio", "profesional"]
    SALT = b"\x85N\xbf\xf5\xee\x1e\xebAk\x1eYWW\x98B\x11" #should be received from .env

#static methods

    @staticmethod
    def __commit_transaction(conn:sqlite3.Connection)->None:
        if conn.in_transaction:
            conn.execute("COMMIT")

#base methods

    def __init__(self, path:str = './sqlite_tables/Users.db'):
        self.__path = path
        self.conn = sqlite3.connect(path)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.__initialize_tables()

    def __del__(self):
        self.conn.close()

# initialization methods

    def __initialize_tables(self):
        self.conn.execute("""
        CREATE TABLE IF NOT EXISTS Users (
            id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            user_role TEXT NOT NULL DEFAULT "ciudadano",
            password TEXT NOT NULL
        )
        """) #password is binary
        self.__commit_transaction(self.conn)


# create new user

    def create_user(self, username:str, user_role:str, password:str)->dict:
        if user_role not in self.USER_TYPES:
            return {"error":"invalid user type"}
        exists = self.conn.execute("""
                                   SELECT COUNT(*) 
                                    FROM Users 
                                    WHERE username = ? """,
                                   (username,))
        if exists.fetchone()[0] == 1:
            return {"ERROR":"username already exists"}
        salt = self.SALT
        password = scrypt(password.encode(), salt=salt, n=2**16, r=16, p=1)

        self.conn.execute(""" INSERT OR IGNORE INTO Users (username, user_role, password) VALUES (?, ?, ?)""",
                          (username, user_role, password.decode("utf-8")))
        self.__commit_transaction(self.conn)
        return {"success": True}

# check if login success

    def login(self, username:str, password:str)->dict:
        user = self.conn.execute("""
                                   SELECT id, username, user_role, password 
                                    FROM Users 
                                    WHERE username = ? """,
                                   (username,)).fetchone()
        if user is None:
            return{"error":"invalid username or password"}

        salt = self.SALT
        candidate = scrypt(password.encode(), salt=salt, n=2**16, r=16, p=1)

        id_, username, user_role, password = user[0], user[1], user[2], user[3]

        if hmac.compare_digest(password.encode("utf-8"), candidate):
            return {"id":id_, "username":username, "user_role":user_role}

        return {"error": "invalid username or password"}

#utility methods

    def restart_db(self):
        """if there is a db error"""
        self.conn.close()
        self.conn = sqlite3.connect(self.__path)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.__initialize_tables()


    def check_token(self, token:dict)->bool:
        if not (token["user_role"] in self.USER_TYPES):
            return False

        check_name = self.conn.execute(""" SELECT username FROM Users WHERE id = ? """,
                                       (token["id"],)).fetchone()
        if check_name is None:
            return False

        if check_name[0] != token["username"]:
            return False

        return True


    def all_users_all_info(self):
        cursor = self.conn.execute(""" SELECT id, username, user_role, password FROM Users """)
        ret = {}
        for row in cursor:
            ret[row[0]] = {"username":row[1], "user_role":row[2], "encrypted_password":row[3]}
        return ret


    def specific_user_limited_info(self, id_:int)->dict:
        """no encoded password"""
        row = self.conn.execute(""" SELECT id, username, user_role FROM Users WHERE id = ? """,
                                   (id_,)).fetchone()
        if row is None:
            return {"error":"user not found"}

        return {row[0]: {"username":row[1], "user_role":row[2]}}



class IdempotencyTableManager:

#statics
    @staticmethod
    def __commit_transaction(conn:sqlite3.Connection)->None:
        if conn.in_transaction:
            conn.execute("COMMIT")

#base methods
    def __init__(self, path:str = './sqlite_tables/Idempotency.db'):
        self.__path = path
        self.conn = sqlite3.connect(path)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.__initialize_tables()



    def __del__(self):
        self.conn.close()

# init methods
    def __initialize_tables(self):
        self.conn.execute("""
        CREATE TABLE IF NOT EXISTS identity_indempotency (
            uid TEXT NOT NULL,
            request_name TEXT NOT NULL,
            response TEXT NOT NULL,
            UNIQUE (uid,request_name),
            PRIMARY KEY (uid,request_name)
        )
        """) #password is binary
        self.__commit_transaction(self.conn)

# utility methods

    def restart_db(self):
        """if there is a db error"""
        self.conn.close()
        self.conn = sqlite3.connect(self.__path)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.__initialize_tables()

# store and find or fail

    def store(self,uid:str, request_name:str, response:dict)->None:
        response = json.dumps(response)
        self.conn.execute("""
        INSERT OR REPLACE INTO identity_indempotency (uid, request_name, response) VALUES (?, ?, ?) 
        """, (uid, request_name, response))
        self.__commit_transaction(self.conn)


    def load(self,uid:str, request_name :str)->dict|None:
        cursor = self.conn.execute("""
        SELECT response FROM identity_indempotency WHERE uid = ? AND request_name = ?
        """, (uid, request_name))

        if cursor.rowcount == 0:
            return None
        return json.loads(cursor.fetchone()[0])
        









