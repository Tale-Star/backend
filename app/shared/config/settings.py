"""Settings cargados desde variables de entorno o un archivo .env local."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AnyHttpUrl, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuración de ejecución del backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        env_ignore_empty=True,
        hide_input_in_errors=True,
    )

    app_name: str = "Tale Star API"
    app_env: Literal["local", "test", "production"] = "local"
    app_debug: bool = False
    log_level: Literal["CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"] = "INFO"
    database_url: str = Field(default="sqlite:///./data/talestar.db", repr=False)
    assets_directory: Path = Path("./data/assets")
    media_directory: Path = Path("./data/media")
    gpu_queue_lock_path: Path = Path("./data/gpu-queue.lock")
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    sqlite_busy_timeout_ms: int = Field(default=5000, gt=0)
    jwt_secret_key: SecretStr = SecretStr(
        "development-only-change-this-jwt-secret-before-deployment-32chars"
    )
    jwt_access_token_minutes: int = Field(default=30, gt=0, le=1440)

    image_generator: Literal["fake", "zimage", "comfyui", "fixture"] = "fixture"
    music_generator: Literal["fake", "acestep", "fixture"] = "fixture"
    demo_fixtures_directory: Path = Path("./fixtures")
    demo_generation_delay_seconds: float = Field(default=2, ge=0, le=30)
    model_cache_directory: Path = Path("./data/model-cache")
    model_downloads_enabled: bool = True
    prompt_translation_model: str = "Helsinki-NLP/opus-mt-es-en"
    prompt_translation_cpu_threads: int = Field(default=2, ge=1)

    zimage_model_path: str = "Tongyi-MAI/Z-Image-Turbo"
    zimage_model_variant: Literal["z-image-turbo"] = "z-image-turbo"
    zimage_device: Literal["auto", "cuda", "cpu"] = "auto"
    zimage_dtype: Literal["auto", "bfloat16", "float16", "float32"] = "bfloat16"
    zimage_cpu_offload: bool = True
    zimage_sequential_cpu_offload: bool = True
    zimage_width: int = Field(default=512, ge=256, le=1536, multiple_of=16)
    zimage_height: int = Field(default=512, ge=256, le=1536, multiple_of=16)
    zimage_inference_steps: int = Field(default=8, ge=1, le=50)
    zimage_upscale_factor: int = Field(default=2, ge=1, le=2)
    zimage_scheduler_shift: float = Field(default=1.0, gt=0, le=10)
    zimage_guidance_scale: float = Field(default=0.0, ge=0, le=10)
    zimage_style_profiles_file: Path | None = None
    zimage_lora_directory: Path = Path("./data/model-cache/loras")

    comfyui_url: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:8188")
    comfyui_unet_name: str = Field(default="z_image_turbo_bf16.safetensors", min_length=1)
    comfyui_clip_name: str = Field(default="qwen_3_4b.safetensors", min_length=1)
    comfyui_vae_name: str = Field(default="ae.safetensors", min_length=1)
    comfyui_width: int = Field(default=720, ge=256, le=1536, multiple_of=16)
    comfyui_height: int = Field(default=720, ge=256, le=1536, multiple_of=16)
    comfyui_inference_steps: int = Field(default=12, ge=1, le=50)
    comfyui_guidance_scale: float = Field(default=1.0, ge=0, le=10)
    comfyui_scheduler_shift: float = Field(default=1.0, gt=0, le=10)
    comfyui_sampler: str = Field(default="euler", min_length=1)
    comfyui_scheduler: str = Field(default="simple", min_length=1)
    comfyui_upscale_factor: int = Field(default=1, ge=1, le=2)
    comfyui_timeout_seconds: float = Field(default=900, gt=0)
    comfyui_handoff_timeout_seconds: float = Field(default=45, gt=0)

    acestep_project_root: Path | None = None
    acestep_model_config: str = "acestep-v15-turbo"
    acestep_device: Literal["auto", "cuda", "cpu", "mps", "xpu"] = "auto"
    acestep_offload_to_cpu: bool = True
    acestep_offload_dit_to_cpu: bool = True
    acestep_quantization: Literal["none", "int8_weight_only", "fp8_weight_only", "w8a8_dynamic"] = (
        "none"
    )

    @model_validator(mode="after")
    def validate_production_jwt_secret(self) -> Settings:
        if self.app_env == "production":
            secret = self.jwt_secret_key.get_secret_value().strip()
            if secret.startswith("development-only-") or len(secret.encode()) < 32:
                raise ValueError("JWT_SECRET_KEY requiere una clave privada de al menos 32 bytes.")
        return self


@lru_cache
def get_settings() -> Settings:
    """Devuelve settings cacheados para el proceso actual."""
    return Settings()
