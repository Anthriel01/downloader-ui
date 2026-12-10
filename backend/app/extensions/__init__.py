"""Built-in extensions. Register new ones in ``app/container.py``."""
from .popular_videos import PopularVideosExtension
from .speech_dataset import SpeechDatasetExtension

__all__ = ["PopularVideosExtension", "SpeechDatasetExtension"]
