"""أنواع بسيطة بنفس أسماء google.genai.types يلي بيستعملها Ryn."""


class _Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return None


class Content(_Obj): pass
class Blob(_Obj): pass
class FileData(_Obj): pass
class GenerateContentConfig(_Obj): pass
class HttpOptions(_Obj): pass
class ThinkingConfig(_Obj): pass
class Tool(_Obj): pass
class GoogleSearch(_Obj): pass


class Part(_Obj):
    @classmethod
    def from_bytes(cls, data, mime_type):
        return cls(inline_data=Blob(data=data, mime_type=mime_type))
