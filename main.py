import os
import requests
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
import yt_dlp
import google.generativeai as genai

# ====== 1. KONFIGURASI API ======
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)

# ====== 2. AMBIL MULTIPLE DATA HEATMAP ======
def get_multiple_heatmap_clips(video_url, max_clips=3):
    """Mengambil beberapa titik puncak teramai dari grafik YouTube"""
    ydl_opts = {'keepvideo': False, 'skip_download': True}
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        try:
            info = ydl.extract_info(video_url, download=False)
            heatmap = info.get('heatmap')
            title = info.get('title', 'Video')
            
            if not heatmap:
                return None, title
            
            # Urutkan heatmap berdasarkan nilai interaksi tertinggi ke terendah
            sorted_heatmap = sorted(heatmap, key=lambda x: x['value'], reverse=True)
            
            # Ambil top 3 atau top 5 segmen teramai yang tidak saling tumpang tindih terlalu dekat
            clips_ranges = []
            for point in sorted_heatmap:
                start = point['start_time']
                end = point['end_time']
                
                # Validasi agar jarak antar potongan tidak terlalu menempel
                if not any(abs(start - existing[0]) < 30 for existing in clips_ranges):
                    clips_ranges.append((start, end))
                
                if len(clips_ranges) >= max_clips:
                    break
                    
            return clips_ranges, title
        except Exception as e:
            print(f"Error Heatmap: {e}")
            return None, "Video YouTube"

# ====== 3. ANALISIS MULTI-CLIPS DENGAN GEMINI AI ======
def analyze_multi_clips(title, clips_ranges):
    if not GEMINI_API_KEY:
        return "⚠️ Gemini API tidak aktif. Analisis dilewati."
    
    ranges_text = ""
    for i, r in enumerate(clips_ranges, 1):
        ranges_text += f"Clip {i}: Detik ke {int(r[0])} sampai {int(r[1])}\n"

    prompt = f"""
    Kamu adalah seorang ahli algoritma konten video pendek (TikTok, Shorts, Reels).
    Saya punya video berjudul: "{title}"
    Berdasarkan data penonton YouTube, ada {len(clips_ranges)} bagian paling ramai berikut:
    {ranges_text}
    
    Berikan analisis singkat, prediksi skor FYP (0-100%) untuk masing-masing clip, beserta ide teks Hook/Judul yang wajib ditaruh di dalam video agar penonton tidak scroll!
    """
    try:
        model = genai.GenerativeModel("gemini-1.5-flash")
        response = model.generate_content(prompt)
        return response.text
    except Exception as e:
        return f"Gagal analisis AI: {e}"

# ====== 4. EDIT VIDEO VERTICAL (9:16) ======
def process_vertical_video(video_url, start, end, clip_index):
    # Padding 10 detik sebelum & sesudah aksi sesuai spesifikasi gaming/vlog
    start_padded = max(0, start - 10)
    end_padded = end + 10
    
    out_filename = f"clip_{clip_index}.mp4"
    
    ydl_opts = {
        'format': 'mp4',
        'outtmpl': out_filename,
        'download_ranges': lambda info_dict, ctx: [{'start_time': start_padded, 'end_time': end_padded}],
        'force_keyframes_at_cuts': True,
    }
    
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([video_url])
        
    return out_filename

# ====== 5. LOGIKA BOT TELEGRAM ======
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🤖 *AI Multi-Clipper Bot Siap Beraksi!*\n\n"
        "Kirimkan link video YouTube panjang ke sini. Saya akan otomatis mendeteksi *3 bagian paling viral sekaligus* berdasarkan grafik penonton, membuat analisis FYP, lalu mengirimkan semua videonya kepada Anda.",
        parse_mode="Markdown"
    )

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    url = update.message.text
    
    if not ("youtube.com" in url or "youtu.be" in url):
        await update.message.reply_text("❌ Kirimkan link YouTube yang valid ya!")
        return
        
    status_msg = await update.message.reply_text("🔍 Membaca grafik heatmap untuk mencari 3 titik puncak teramai...")
    
    clips_ranges, title = get_multiple_heatmap_clips(url, max_clips=3)
    
    if not clips_ranges:
        await status_msg.edit_text("⚠️ Heatmap tidak ditemukan atau video terlalu pendek. Mengambil 1 clip standar 30 detik...")
        clips_ranges = [(0, 30)]
    
    await status_msg.edit_text("🧠 Gemini AI sedang menganalisis potensi FYP ke-3 clip tersebut...")
    analisis_hasil = analyze_multi_clips(title, clips_ranges)
    
    # Kirim Laporan Analisis Gabungan
    await update.message.reply_text(
        f"🎬 *ANALISIS MULTI-CLIPS VIDEO:* {title}\n\n"
        f"{analisis_hasil}\n\n"
        f"⏳ *Proses pembuatan dan pengiriman {len(clips_ranges)} video pendek dimulai secara berurutan...*",
        parse_mode="Markdown"
    )
    
    # Proses download dan kirim satu per satu
    for index, r in enumerate(clips_ranges, 1):
        try:
            await status_msg.edit_text(f"⏳ Sedang memproses dan memotong Clip ke-{index}...")
            video_file_path = process_vertical_video(url, r[0], r[1], index)
            
            await status_msg.edit_text(f"🚀 Mengirimkan Clip ke-{index} ke Telegram Anda...")
            with open(video_file_path, 'rb') as video:
                await update.message.reply_video(
                    video=video,
                    caption=f"✅ *Clip {index} Berhasil Dipotong!*\n🎯 Detik Asli: {int(r[0])}s - {int(r[1])}s\n\nSiap diupload ke TikTok / Shorts!",
                    parse_mode="Markdown"
                )
            
            # Hapus file sampah agar space server tidak penuh
            os.remove(video_file_path)
            
        except Exception as e:
            await update.message.reply_text(f"❌ Gagal memproses Clip ke-{index}: {e}")
            
    await status_msg.edit_text("✨ Semua clip selesai diproses dan dikirim!")

if __name__ == '__main__':
    if not TELEGRAM_TOKEN:
        print("Error: TELEGRAM_TOKEN tidak ditemukan!")
    else:
        print("Bot Multi-Clipper Aktif...")
        app = Application.builder().token(TELEGRAM_TOKEN).build()
        app.add_handler(CommandHandler("start", start_command))
        app.add_handler(filters.TEXT & ~filters.COMMAND, handle_message)
        app.run_polling()