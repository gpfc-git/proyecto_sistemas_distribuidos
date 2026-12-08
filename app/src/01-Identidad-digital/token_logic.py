import json
import datetime
from xmlrpc.client import METHOD_NOT_FOUND

import cryptography

#from .Redis_methods import RedisConnection
from .Tables_logic import UsersTableManager

from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.asymmetric import rsa, padding



def load_rsa_key_from_string(key_string:str):
    """returns None or cryptography.hazmat.primitives.*.*.*PrivateKey"""
    try:
        ret = serialization.load_pem_private_key(
            key_string.encode("utf-8"),
            password=None,
        )
        return ret

    except ValueError as e:
        return None
    except TypeError as e:
        return None
    return None


# as redis may not be in use
# def get_redis_pub_keys(connection: RedisConnection)->list[str]|None:
#     """ for now without redis"""
#     # red = connection.get_public_keys
#     # if type(red) is not dict:
#     #     return None
#     #
#     # ret:list = [v.decode() for _, v in red.items()]
#     # return ret
#
#     return None


def RSA_token_validation(token:bytes, pub_keys:list[str])->dict|None:
    """ returns none on failure to decrypt into a json loaded dict"""
    attempt: dict|None = None
    for pub_key in pub_keys:
        key = load_rsa_key_from_string(pub_key)
        if key is None: continue ;

        try:
            decrypted = key.decrypt(
                token, padding.OAEP(
                mgf=padding.MGF1(algorithm=hashes.SHA256()),
                algorithm=hashes.SHA256(),
                label=None
            ))
            attempt = json.loads(decrypted.decode("utf-8"), ensure_ascii=False)
            return attempt
        except json.decoder.JSONDecodeError | AttributeError:
            continue
    return None


def data_token_validation(token:dict, usertable:UsersTableManager)->bool:
    """ Checks that all data fields are present with the correct type,
    and that the token is not expired"""
    if not all(field in token.keys() for field in ["id", "username", "user_role", "expiration"]):
        return False

    if not (isinstance(token["id"], int) and isinstance(token["username"], str) and isinstance(token["user_role"], str)
        and isinstance(token["expiration"], int) and token["expiration"] > datetime.datetime.now().timestamp()):
        return False

    if not usertable.check_token(token):
        return False
    return True


def full_token_validation(token :bytes, usertable :UsersTableManager, # connection :RedisConnection,
                          default_key:str)->dict|None:

    # for now without redis
    #keys = get_redis_pub_keys(connection)
    keys = None
    if keys is None:
        keys = [default_key]

    translated = RSA_token_validation(token, keys)
    if translated is None:
        return None

    if data_token_validation(translated,usertable):
        return translated
    return None



