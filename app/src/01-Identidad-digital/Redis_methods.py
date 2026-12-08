from selectors import SelectSelector

import redis
import datetime
import json


class RedisConnection:
    active_redis:bool = False
    main_active:bool
    backup_active:bool


    def __init__(self, host_main:str='localhost', host_backup:str='localhost',
                 port_main:int=6379, port_backup:int=6380,
                 db_main: int = 0, db_backup: int = 0,
                 password_main:str|None=None, password_backup:str|None=None,
                 ):
        try:
            self.__main_connection = redis.Redis(
                host=host_main, port=port_main, db=db_main, password=password_main)
            self.main_active = True
        except redis.ConnectionError:
            self.main_active = False

        try:
            self.__backup_connection = redis.Redis(
                host=host_backup, port=port_backup, db=db_backup, password=password_backup)
            self.backup_active = True
        except redis.ConnectionError:
            self.backup_active = False

        self.active_redis = self.main_active or self.backup_active


# redis base methods
    def __redis_get(self, key:str)->str:
        if self.main_active:
            return str(self.__main_connection.get(key))
        elif self.backup_active:
            return str(self.__backup_connection.get(key))
        return json.dumps({"error":"No redis connection currently active"}, ensure_ascii=False, indent=4)


    def __redis_set(self, key:str, value, ttl:str|None = None)->bool:
        ret = False
        if self.main_active:
            self.__main_connection.set(key, value, ex=ttl)
            ret = True
        if self.backup_active:
            self.__backup_connection.set(key, value, ex=ttl)
            ret = True
        return ret


# properties
    @property
    def connected(self):
        return self.active_redis

    @property
    def get_public_keys(self):
        if self.main_active:
            return self.__main_connection.hgetall('identidad:jws:public')
        elif self.backup_active:
            return self.__backup_connection.hgetall('identidad:jws:public')

        return {"error":"No redis connection currently active"}

# RSA method
    def add_new_public_key(self, public_key:bytes) -> float|int:
        """ returns the recommended remake timer,
        by logic it recreates a rsa key every hour aprox, and one expires every 1 and a half hours"""

        REDIS_PATH:str = "identidad:jws:public"
        timestamp = datetime.datetime.now().timestamp()
        path = REDIS_PATH + ":" + str(timestamp)
        # has to be a set as lists don't have expiration
        if self.__redis_set(path, public_key, ttl="4400"): # 1.5 hours
            return timestamp + 3600 # recommended reset every hour
        return -1

#maybe not
    #can substitute with a plain and simple expiration field in the token
    def add_registered_token(self, token_uid:str, username:int) -> bool:
        REDIS_PATH:str = "identidad:jws:activos"
        key = REDIS_PATH + ":" + str(token_uid)
        return self.__redis_set(key, username, ttl="900") # 15 minutes











