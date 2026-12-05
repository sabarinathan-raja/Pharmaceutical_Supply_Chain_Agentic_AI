
import re
import unicodedata


class TextCleaner:

    @staticmethod
    def clean(text: str) -> str:
        if not isinstance(text, str):
            raise TypeError("Text must be a string")

        text = unicodedata.normalize("NFKC", text)

        text = text.replace("\x00", " ")
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)

        lines = [
            line.strip()
            for line in text.splitlines()
        ]

        return "\n".join(
            line for line in lines if line
        ).strip()
