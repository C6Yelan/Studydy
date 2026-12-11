import os


def worker_environment():
    env = os.environ.copy()
    env.pop("STUDYDY_PODCAST_PROVIDER_TOKEN", None)
    return env
