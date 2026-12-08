import multiprocessing
from multiprocessing import Process, Condition, RLock
import datetime
import json

from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.asymmetric import rsa, padding

#from .Redis_methods import RedisConnection


# if any one got the funny idea to tinker with the hash
# kind reminder to RTFM
#url:https://cryptography.io/en/50.0.1/hazmat/primitives/asymmetric/rsa/



class EncryptionRSA:
    TOKEN_TTL:int = 900
    __end_loop : bool = False

    # Locks
    __act_lock = RLock()
    __key_pair_lock = RLock()
    __cond = Condition(__act_lock)

    #threads
    #__rsa_regen_thread: multiprocessing.Process|None = None


    # keys for RS256
    __private_key = None
    __public_key = None

    #Redis
    #__connection : RedisConnection


#base methods
    def __init__(self) :
        self.__recreate_key_pair_lock()


    # No redis no need
    # def __init__(self, connection: RedisConnection|None = None , with_thread:bool=False):
    #     if connection is not None:
    #         self.__connection = connection
    #
    #     if with_thread:
    #         pass
    #         # TODO: crate thread
    #     else:
    #
    #         self.__recreate_key_pair_lock()
    #         self.__send_public_key_lock()



    def __del__(self):
        self.__end_loop = True
        if self.__rsa_regen_thread is not None:
            self.__rsa_regen_thread.join()

#properties
    #keys get encoded in utf-8
    @property
    def decode_key(self):
        return self.__private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption()
        ).decode("utf-8")

    @property
    def public_key(self):
        return self.__public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo
        ).decode("utf-8")

#RSA stuff
    def __recreate_key_pair_lock(self):
        self.__key_pair_lock.acquire()
        self.__private_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=4096
        )
        self.__public_key = self.__private_key.public_key()
        self.__key_pair_lock.release()


    def __load_key_pair_lock(self):
        # if we do this through a .env file
        # we can set the file locations for a rsa private key load
        # and then just generate the public
        pass


    # option for redis in case we want a key regen every hour
    # def __send_public_key_lock(self)->int:
    #     with self.__key_pair_lock:
    #         return self.__connection.add_new_public_key(self.decode_key)
    #
    #
    # def __reactivation_loop(self):
    #     in_loop = True
    #     expiration_rsa = -1
    #     while in_loop:
    #         with self.__cond:
    #             self.__cond.wait(600)
    #             if expiration_rsa <= datetime.datetime.now().timestamp():
    #                 self.__recreate_key_pair_lock()
    #                 self.__send_public_key_lock()
    #             elif self.__end_loop:
    #                 in_loop = False


#base functions

    def encrypt(self, item:dict)->bytes:
        #por defecto
        encoded = json.dumps(item, ensure_ascii=False).encode("utf-8")
        encoded = self.__private_key.decrypt(encoded, padding.OAEP(
            mgf=padding.MGF1(algorithm=hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=None
        ))
        return encoded

    def decrypt(self, encoded:bytes)->dict|None:
        plaintext = self.__private_key.decrypt(encoded, padding.OAEP(
            mgf=padding.MGF1(algorithm=hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=None
        ))
        try:
            return json.loads(plaintext.decode("utf-8"))
        except json.decoder.JSONDecodeError:
            pass
        return None









