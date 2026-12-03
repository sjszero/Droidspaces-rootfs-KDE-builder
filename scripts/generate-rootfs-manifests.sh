#!/usr/bin/env bash
set -euo pipefail

usage() {
  echo "用法：$0 --assets DIR --matrix JSON --build-id ID --release-url URL --output FILE" >&2
  exit 2
}

ASSETS_DIR=''
MATRIX=''
BUILD_ID=''
RELEASE_URL=''
OUTPUT=''
while [[ $# -gt 0 ]]; do
  [[ $# -ge 2 ]] || usage
  case "$1" in
    --assets) ASSETS_DIR="$2"; shift 2 ;;
    --matrix) MATRIX="$2"; shift 2 ;;
    --build-id) BUILD_ID="$2"; shift 2 ;;
    --release-url) RELEASE_URL="$2"; shift 2 ;;
    --output) OUTPUT="$2"; shift 2 ;;
    *) usage ;;
  esac
done
[[ -d "$ASSETS_DIR" && -n "$RELEASE_URL" && -n "$OUTPUT" ]] || usage
[[ "$BUILD_ID" =~ ^v[0-9]{8}-[0-9]{6}$ && -n "$MATRIX" ]] || usage

declare -A distro_name=(
  [Debian-13]='Debian 13' [Ubuntu-26]='Ubuntu 26.04'
  [Fedora-43]='Fedora 43' [Fedora-44]='Fedora 44' [Fedora-45]='Fedora 45' [Arch]='Arch Linux'
)
declare -A distro_id=(
  [Debian-13]='Debian' [Ubuntu-26]='Ubuntu'
  [Fedora-43]='Fedora' [Fedora-44]='Fedora' [Fedora-45]='Fedora' [Arch]='Arch'
)
declare -A desktop_name=(
  [kde]='KDE Plasma' [kde-mobile]='KDE Plasma Mobile' [gnome]='GNOME'
  [anland-next]='Anland Next' [niri]='Niri' [hyprland]='Hyprland'
  [mango]='Mango' [denial]='Denial'
)
declare -A desktop_label=(
  [kde]='KDE' [kde-mobile]='KDE mobile' [gnome]='GNOME'
  [anland-next]='Anland Next' [niri]='Niri' [hyprland]='Hyprland'
  [mango]='Mango' [denial]='Denial'
)
declare -A distro_detail_zh=(
  [Debian-13]='基于 Debian 13 Trixie ARM64，预装常用容器工具、网络与 SSH 支持'
  [Ubuntu-26]='基于 Ubuntu 26.04 ARM64，预装常用容器工具、网络与 SSH 支持'
  [Fedora-43]='基于 Fedora 43 ARM64，包含 DNF 管理工具、网络与 SSH 支持'
  [Fedora-44]='基于 Fedora 44 ARM64，包含 DNF 管理工具、网络与 SSH 支持'
  [Fedora-45]='基于 Fedora 45 ARM64，包含 DNF 管理工具、网络与 SSH 支持'
  [Arch]='基于 Arch Linux ARM 滚动发行版，包含 Pacman、网络与 SSH 支持'
)
declare -A distro_detail_en=(
  [Debian-13]='Based on Debian 13 Trixie for ARM64, with common container utilities, networking, and SSH support'
  [Ubuntu-26]='Based on Ubuntu 26.04 for ARM64, with common container utilities, networking, and SSH support'
  [Fedora-43]='Based on Fedora 43 for ARM64, with DNF tools, networking, and SSH support'
  [Fedora-44]='Based on Fedora 44 for ARM64, with DNF tools, networking, and SSH support'
  [Fedora-45]='Based on Fedora 45 for ARM64, with DNF tools, networking, and SSH support'
  [Arch]='Based on rolling Arch Linux ARM, with Pacman, networking, and SSH support'
)
declare -A desktop_detail_zh=(
  [kde]='集成 Plasma 桌面、Anland 专用 KWin/Xwayland、Dolphin 文件管理器、Konsole 终端和系统设置'
  [kde-mobile]='集成面向触屏的 Plasma Mobile、Maliit 屏幕键盘、Angelfish 浏览器和 Anland Wayland 会话'
  [gnome]='集成 GNOME Shell、Mutter、设置中心、文件管理器、终端、密钥环和常用桌面应用'
  [anland-next]='提供 Anland Next 会话、rootless Xwayland 与 mini-wm，适合在轻量图形环境中运行桌面应用'
  [niri]='提供 Niri 平铺合成器、Wayland 门户、终端、状态栏、音频服务和常用字体，不预装完整桌面套件'
  [hyprland]='提供 Hyprland 合成器、Wayland 门户、Kitty 终端、文件管理器、音频服务和常用字体'
  [mango]='提供 Mango 合成器、Wayland 门户、Rofi 菜单、终端、音频服务和常用字体，不预装完整桌面套件'
  [denial]='提供 Denial 合成器、Wayland 门户、Alacritty 终端、Fuzzel 启动器和 PipeWire 音频基础环境'
)
declare -A desktop_detail_en=(
  [kde]='Includes the Plasma desktop, Anland-patched KWin/Xwayland, Dolphin file manager, Konsole terminal, and system settings'
  [kde-mobile]='Includes touch-focused Plasma Mobile, the Maliit on-screen keyboard, Angelfish browser, and an Anland Wayland session'
  [gnome]='Includes GNOME Shell, Mutter, Settings, Files, Terminal, keyring integration, and common desktop applications'
  [anland-next]='Provides the Anland Next session, rootless Xwayland, and mini-wm for running desktop applications in a lightweight graphical environment'
  [niri]='Provides the Niri tiling compositor, Wayland portals, terminal, status bar, audio services, and common fonts without a full desktop suite'
  [hyprland]='Provides the Hyprland compositor, Wayland portals, Kitty terminal, file manager, audio services, and common fonts'
  [mango]='Provides the Mango compositor, Wayland portals, Rofi menu, terminal, audio services, and common fonts without a full desktop suite'
  [denial]='Provides the Denial compositor, Wayland portals, Alacritty terminal, Fuzzel launcher, and a PipeWire audio base'
)

if ! matrix_rows="$(jq -er '
  def slug: type == "string" and test("^[A-Za-z0-9][A-Za-z0-9-]*$");
  to_entries[]
  | .key as $language
  | if ($language == "zh" or $language == "en") and (.value | type == "array" and length > 0)
    then .value[]
    else error("无效的语言或空构建矩阵")
    end
  | if (.template | slug) and (.desktop | slug) and .display_backend == "anland-wayland"
    then [$language, .template, .desktop] | @tsv
    else error("无效的 Wayland 构建矩阵项")
    end
' <<<"$MATRIX")"; then
  echo "无法读取 RootFS 发布矩阵。" >&2
  exit 1
fi

arch=aarch64
declare -A expected_files=() archive_paths=()
while IFS=$'\t' read -r language distro desktop; do
  if [[ -z "${distro_name[$distro]:-}" || -z "${desktop_name[$desktop]:-}" ]]; then
    echo "矩阵包含未知的发行版或桌面：$distro/$desktop" >&2
    exit 1
  fi
  file="$distro-$desktop-Wayland-Droidspaces-rootfs-$arch-$BUILD_ID-$language.tar.xz"
  if [[ -n "${expected_files[$file]:-}" ]]; then
    echo "矩阵包含重复的镜像：$file" >&2
    exit 1
  fi
  expected_files["$file"]="$language $distro $desktop"
done <<<"$matrix_rows"

# 下载时保留各任务的 artifact 目录，以便发现重名资产。
invalid=0
shopt -s globstar nullglob dotglob
for path in "$ASSETS_DIR"/**/*.tar.xz "$ASSETS_DIR"/**/*.tar.xz.sha256; do
  file="${path##*/}"
  file="${file%.sha256}"
  if [[ -z "${expected_files[$file]:-}" || ! -f "$path" || -L "$path" ]]; then
    echo "构建 $BUILD_ID 包含意外资产：$path" >&2
    invalid=1
  elif [[ -n "${archive_paths[$file]:-}" ]]; then
    echo "构建 $BUILD_ID 包含重复资产：${archive_paths[$file]} 和 $path" >&2
    invalid=1
  else
    archive_paths["$file"]="$path"
  fi
done
for file in "${!expected_files[@]}"; do
  if [[ -z "${archive_paths[$file]:-}" ]]; then
    echo "构建 $BUILD_ID 缺少资产：$file" >&2
    invalid=1
  fi
done
(( invalid == 0 )) || exit 1

RELEASE_URL="${RELEASE_URL%/}"
build_date="${BUILD_ID#v}"
mkdir -p -- "$(dirname -- "$OUTPUT")"
output_tmp="$(mktemp -- "$OUTPUT.XXXXXXXX")"
trap 'rm -f -- "$output_tmp"' EXIT
declare -A published_paths=()
{
for file in "${!expected_files[@]}"; do
  read -r language distro desktop <<< "${expected_files[$file]}"
  path="${archive_paths[$file]}"
  published_paths["$path"]=1
  split=false
  split_format=raw
  download_url="$RELEASE_URL/$file"
  if [[ "$path" == *.sha256 ]]; then
    split=true
    archive="${path%.sha256}"
    directory="${archive%/*}"
    for sidecar in "$archive.parts" "$archive.sha256"; do
      [[ -s "$sidecar" && -f "$sidecar" && ! -L "$sidecar" ]] || {
        echo "missing or invalid split metadata: $sidecar" >&2
        exit 1
      }
      published_paths["$sidecar"]=1
    done
    read -r sha256 hashed_name extra < "$archive.sha256"
    [[ "$sha256" =~ ^[[:xdigit:]]{64}$ && "$hashed_name" == "$file" && -z "$extra" ]] || {
      echo "invalid archive hash: $file" >&2
      exit 1
    }
    transport_bytes=0
    part_count=0
    while IFS= read -r part || [[ -n "$part" ]]; do
      [[ -n "$part" ]] || continue
      part_count=$((part_count + 1))
      printf -v expected_zip '%s.zip.%03d' "$file" "$part_count"
      if [[ "$part" == "$expected_zip" ]]; then
        [[ "$split_format" == zip || "$part_count" == 1 ]] || {
          echo "mixed volume formats: $file" >&2
          exit 1
        }
        split_format=zip
      elif [[ "$split_format" == zip || "$part" != "$file.part-"* ||
              ! "${part#"$file.part-"}" =~ ^[0-9]+$ ]]; then
        echo "invalid or out-of-order volume: $part" >&2
        exit 1
      fi
      volume="$directory/$part"
      [[ -s "$volume" && -f "$volume" && ! -L "$volume" && -z "${published_paths[$volume]:-}" ]] || {
        echo "missing, duplicate or invalid volume: $part" >&2
        exit 1
      }
      published_paths["$volume"]=1
      transport_bytes=$((transport_bytes + $(stat -c %s -- "$volume")))
    done < "$archive.parts"
    (( part_count > 0 )) || { echo "empty volume list: $file" >&2; exit 1; }
    if [[ "$split_format" == zip || -e "$archive.size" ]]; then
      [[ -s "$archive.size" && -f "$archive.size" && ! -L "$archive.size" ]] || {
        echo "missing or invalid archive size: $file" >&2
        exit 1
      }
      size_bytes="$(cat -- "$archive.size")"
      [[ "$size_bytes" =~ ^[1-9][0-9]*$ ]] || { echo "invalid archive size: $file" >&2; exit 1; }
      [[ "$split_format" == zip || "$size_bytes" -eq "$transport_bytes" ]] || {
        echo "raw volume size mismatch: $file" >&2
        exit 1
      }
      published_paths["$archive.size"]=1
    else
      size_bytes="$transport_bytes"
    fi
    download_url="$RELEASE_URL/$file.parts"
  else
    sha256="$(sha256sum < "$path")"
    sha256="${sha256%% *}"
    size_bytes="$(stat -c %s -- "$path")"
  fi
  if [[ "$language" == zh ]]; then
    name="${distro_name[$distro]} - ${desktop_label[$desktop]}（Anland Wayland）"
    description="${distro_detail_zh[$distro]}；${desktop_detail_zh[$desktop]}。镜像已配置 Droidspaces 桌面自启动，并启用高通 Adreno/Mesa 支持。"
  else
    name="${distro_name[$distro]} - ${desktop_name[$desktop]} (Anland Wayland)"
    description="${distro_detail_en[$distro]}; ${desktop_detail_en[$desktop]}. The image enables Droidspaces desktop autostart and Qualcomm Adreno/Mesa support."
  fi
  jq -n \
    --arg author 'Gold bug' \
    --arg name "$name" --arg distro "${distro_id[$distro]}" \
    --arg description "$description" --arg architecture "$arch" \
    --arg language "$language" --arg file "${file%.tar.xz}" \
    --arg download_url "$download_url" --arg sha256 "$sha256" \
    --arg version "$BUILD_ID" --arg build_date "${build_date%%-*}" \
    --argjson size_bytes "$size_bytes" \
    --argjson split "$split" --arg split_format "$split_format" \
    '{author:$author,name:$name,distro:$distro,description:$description,architecture:$architecture,language:$language,file:$file,download_url:$download_url,sha256:$sha256,size_bytes:$size_bytes,version:$version,build_date:$build_date} + (if $split then {split:true,split_format:$split_format,parts_url:$download_url} else {} end)'
done
for path in "$ASSETS_DIR"/**/*.tar.xz*; do
  if [[ ! -f "$path" || -L "$path" || -z "${published_paths[$path]:-}" ]]; then
    echo "构建 $BUILD_ID 包含未声明的 RootFS 资产：$path" >&2
    exit 1
  fi
done
} | jq -s 'sort_by(.language, .distro, .name, .architecture)' > "$output_tmp"
mv -f -- "$output_tmp" "$OUTPUT"
