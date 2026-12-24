class APIError(Exception):
    def __init__(self, code, message):
        super().__init__("%s %s" % (code, message))
        self.code, self.message = code, message


class ClientError(APIError):
    pass


class ServerError(APIError):
    pass
