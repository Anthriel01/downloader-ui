"""Built-in extensions. Register new ones in ``app/container.py``."""
from .popular_videos import PopularVideosExtension
from .speech_dataset import SpeechDatasetExtension
from .video_cut import VideoCutExtension

__all__ = ["PopularVideosExtension", "SpeechDatasetExtension", "VideoCutExtension"]
