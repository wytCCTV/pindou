"""
拼豆图纸生成器 - GUI版（支持颜色合并，保留原颜色库）
功能：
- 通过GUI导入单张图片
- 用户指定网格列数/行数（默认50x50），图片缩放到该网格尺寸
- 中值滤波去阴影
- 图案内白色正常转换，图案外白色（缩放后填充背景）不转换
- 颜色合并：将数量少于阈值的颜色合并到最接近的主色（可调阈值）
- 仅对实际用到的颜色重新编号（0,1,2...），未用到的颜色不出现
- 导出图纸图片（仅图片，不导出文本）
"""

import os
import sys
import csv
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from PIL import Image, ImageDraw, ImageFont, ImageTk, ImageFilter

# ==================== 配置参数 ====================
OUTPUT_FOLDER = "./output_image"
BLOCK_SIZE = 40
FONT_SIZE = 20
OUTPUT_PATTERN_IMAGE = True

# 颜色库文件（保持不变）
COLOR_LIBRARY_FILE = "perler_colors.csv"


# ==================== 原有颜色库加载函数（未修改）====================
def load_color_library_from_csv(csv_path):
    """
    从CSV文件中加载颜色库。
    CSV文件应包含 'Name', 'R', 'G', 'B' 列。
    返回颜色名称列表和RGB列表。
    """
    names = []
    rgbs = []
    try:
        with open(csv_path, mode='r', encoding='gbk') as infile:
            reader = csv.DictReader(infile)
            for row in reader:
                name = row['Name']
                r = int(row['R'])
                g = int(row['G'])
                b = int(row['B'])
                names.append(name)
                rgbs.append((r, g, b))
        print(f"成功从 {csv_path} 加载了 {len(names)} 种颜色。")
    except FileNotFoundError:
        print(f"错误：找不到颜色库文件 {csv_path}。请确保文件存在。")
        sys.exit(1)
    except Exception as e:
        print(f"读取颜色库文件时出错：{e}")
        sys.exit(1)
    return names, rgbs


# ==================== 原有颜色匹配函数（未修改）====================
def closest_color(pixel_rgb, color_rgbs):
    """返回与 pixel_rgb 最接近的颜色索引（欧氏距离最小）"""
    min_dist = float('inf')
    best_idx = 0
    r, g, b = pixel_rgb
    for i, (cr, cg, cb) in enumerate(color_rgbs):
        dist = (r - cr) ** 2 + (g - cg) ** 2 + (b - cb) ** 2
        if dist < min_dist:
            min_dist = dist
            best_idx = i
    return best_idx


def quantize_to_palette(image, color_rgbs):
    """将图像量化到指定的颜色库，返回索引图像和颜色统计"""
    if image.mode != 'RGB':
        image = image.convert('RGB')
    width, height = image.size
    pixels = image.load()
    quantized = Image.new('P', (width, height))
    quantized_pixels = quantized.load()
    counts = {}
    for y in range(height):
        for x in range(width):
            rgb = pixels[x, y]
            idx = closest_color(rgb, color_rgbs)
            quantized_pixels[x, y] = idx
            counts[idx] = counts.get(idx, 0) + 1
    return quantized, counts


# ==================== 图纸生成函数（支持重新映射编号）====================
def generate_pattern_image(quantized_image, color_rgbs, block_size, font_size, old_to_new):
    """
    生成图纸图像，使用 old_to_new 映射显示新编号
    old_to_new: dict {原始索引: 新索引}，仅包含实际用到的颜色
    """
    w, h = quantized_image.size
    new_w = w * block_size
    new_h = h * block_size
    pattern = Image.new('RGB', (new_w, new_h), color='white')
    draw = ImageDraw.Draw(pattern)
    try:
        font = ImageFont.truetype("arial.ttf", font_size)
    except:
        try:
            font = ImageFont.truetype("DejaVuSans.ttf", font_size)
        except:
            font = ImageFont.load_default()
    qpix = quantized_image.load()
    for y in range(h):
        for x in range(w):
            old_idx = qpix[x, y]
            if old_idx == -1:  # 无效像素（外部背景）
                continue
            new_idx = old_to_new.get(old_idx, old_idx)
            color = color_rgbs[old_idx]
            left = x * block_size
            top = y * block_size
            right = left + block_size
            bottom = top + block_size
            draw.rectangle([left, top, right, bottom], fill=color)
            draw.rectangle([left, top, right, bottom], outline=(200, 200, 200), width=1)
            brightness = (color[0] * 299 + color[1] * 587 + color[2] * 114) / 1000
            text_color = (0, 0, 0) if brightness > 128 else (255, 255, 255)
            text = str(new_idx)
            bbox = draw.textbbox((0, 0), text, font=font)
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
            tx = left + (block_size - tw) // 2
            ty = top + (block_size - th) // 2
            draw.text((tx, ty), text, fill=text_color, font=font)
    return pattern


# ==================== 颜色合并功能 ====================
def merge_small_colors(effective_counts, total_pixels, color_rgbs, threshold_percent):
    """
    将数量少于阈值（百分比）的颜色合并到最接近的主色。
    返回合并后的统计字典 {原始索引: 新数量} 以及合并映射 {原始索引: 目标索引}
    """
    if total_pixels == 0:
        return effective_counts, {}
    threshold = total_pixels * threshold_percent / 100.0
    # 分离主色（数量 >= 阈值）和杂色（数量 < 阈值）
    main_colors = {idx: cnt for idx, cnt in effective_counts.items() if cnt >= threshold}
    small_colors = {idx: cnt for idx, cnt in effective_counts.items() if cnt < threshold}

    if not main_colors:
        # 如果所有颜色都小于阈值，则保留数量最多的作为主色
        max_idx = max(effective_counts.items(), key=lambda x: x[1])[0]
        main_colors = {max_idx: effective_counts[max_idx]}
        small_colors = {idx: cnt for idx, cnt in effective_counts.items() if idx != max_idx}

    # 为每个杂色找到最接近的主色（基于RGB欧氏距离）
    merge_map = {}
    for small_idx, small_cnt in small_colors.items():
        small_rgb = color_rgbs[small_idx]
        best_main = None
        best_dist = float('inf')
        for main_idx in main_colors.keys():
            main_rgb = color_rgbs[main_idx]
            dist = (small_rgb[0] - main_rgb[0]) ** 2 + (small_rgb[1] - main_rgb[1]) ** 2 + (small_rgb[2] - main_rgb[2]) ** 2
            if dist < best_dist:
                best_dist = dist
                best_main = main_idx
        if best_main is not None:
            merge_map[small_idx] = best_main
            main_colors[best_main] = main_colors.get(best_main, 0) + small_cnt

    return main_colors, merge_map


# ==================== GUI主窗口 ====================
class PerlerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("拼豆图纸生成器")
        self.root.geometry("1100x750")

        # 加载颜色库（原有逻辑，未修改）
        self.color_names, self.color_rgbs = load_color_library_from_csv(COLOR_LIBRARY_FILE)

        # 状态变量
        self.current_image = None
        self.current_path = None
        self.pattern = None
        self.stats = None          # 新统计 {新索引: 数量}
        self.old_to_new = {}

        self.create_widgets()

    def create_widgets(self):
        # 顶部按钮栏
        ctrl = tk.Frame(self.root)
        ctrl.pack(pady=10, fill=tk.X)

        tk.Button(ctrl, text="导入图片", command=self.load_image, width=10,
                  bg="#4CAF50", fg="white").pack(side=tk.LEFT, padx=5)
        tk.Button(ctrl, text="开始转换", command=self.convert, width=10,
                  bg="#2196F3", fg="white").pack(side=tk.LEFT, padx=5)
        tk.Button(ctrl, text="导出图片", command=self.export, width=10,
                  bg="#FF9800", fg="white").pack(side=tk.LEFT, padx=5)

        # 参数设置区
        param = tk.LabelFrame(self.root, text="拼豆数量控制与颜色合并")
        param.pack(pady=5, fill=tk.X, padx=10)

        # 第一行：网格参数
        row1 = tk.Frame(param)
        row1.pack(fill=tk.X, pady=2)
        tk.Label(row1, text="列数(宽):").pack(side=tk.LEFT, padx=5)
        self.cols_var = tk.IntVar(value=50)
        tk.Spinbox(row1, from_=10, to=100, textvariable=self.cols_var, width=6).pack(side=tk.LEFT, padx=5)
        tk.Label(row1, text="行数(高):").pack(side=tk.LEFT, padx=5)
        self.rows_var = tk.IntVar(value=50)
        tk.Spinbox(row1, from_=10, to=80, textvariable=self.rows_var, width=6).pack(side=tk.LEFT, padx=5)
        tk.Label(row1, text="格子大小(px):").pack(side=tk.LEFT, padx=5)
        self.block_var = tk.IntVar(value=BLOCK_SIZE)
        tk.Spinbox(row1, from_=20, to=80, textvariable=self.block_var, width=6).pack(side=tk.LEFT, padx=5)

        # 第二行：颜色合并选项
        row2 = tk.Frame(param)
        row2.pack(fill=tk.X, pady=2)
        self.enable_merge = tk.BooleanVar(value=True)
        tk.Checkbutton(row2, text="启用颜色合并", variable=self.enable_merge).pack(side=tk.LEFT, padx=5)
        tk.Label(row2, text="合并阈值(%) :").pack(side=tk.LEFT, padx=5)
        self.merge_threshold = tk.DoubleVar(value=5.0)
        tk.Spinbox(row2, from_=0.5, to=20.0, increment=0.5, textvariable=self.merge_threshold, width=6).pack(side=tk.LEFT, padx=5)
        tk.Label(row2, text="(数量少于该百分比的颜色将被合并到最近的主色)").pack(side=tk.LEFT, padx=5)

        # 图像显示区
        img_frame = tk.Frame(self.root)
        img_frame.pack(pady=10, fill=tk.BOTH, expand=True, padx=10)

        left = tk.LabelFrame(img_frame, text="原始图片")
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=5)
        self.orig_label = tk.Label(left, relief=tk.SUNKEN, bg="#f0f0f0")
        self.orig_label.pack(fill=tk.BOTH, expand=True)

        right = tk.LabelFrame(img_frame, text="拼豆图纸结果")
        right.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=5)
        self.res_label = tk.Label(right, relief=tk.SUNKEN, bg="#f0f0f0")
        self.res_label.pack(fill=tk.BOTH, expand=True)

        # 统计信息区
        stats_frame = tk.LabelFrame(self.root, text="颜色统计（合并后）")
        stats_frame.pack(pady=10, fill=tk.BOTH, expand=True, padx=10)
        self.stats_text = tk.Text(stats_frame, height=8, font=("Courier", 10))
        self.stats_text.pack(fill=tk.BOTH, expand=True)
        scroll = tk.Scrollbar(self.stats_text)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.stats_text.config(yscrollcommand=scroll.set)
        scroll.config(command=self.stats_text.yview)

        self.status_var = tk.StringVar(value="就绪")
        status_bar = tk.Label(self.root, textvariable=self.status_var, relief=tk.SUNKEN, anchor=tk.W)
        status_bar.pack(side=tk.BOTTOM, fill=tk.X)

    def load_image(self):
        path = filedialog.askopenfilename(
            title="选择图片",
            filetypes=[("图片文件", "*.png *.jpg *.jpeg *.bmp *.gif"), ("所有文件", "*.*")]
        )
        if path:
            self.current_path = path
            self.current_image = Image.open(path)
            preview = self.current_image.copy()
            preview.thumbnail((400, 400))
            photo = ImageTk.PhotoImage(preview)
            self.orig_label.config(image=photo, text="")
            self.orig_label.image = photo
            self.status_var.set(f"已加载: {os.path.basename(path)}")

    def convert(self):
        if self.current_image is None:
            messagebox.showwarning("警告", "请先导入图片")
            return

        self.status_var.set("正在转换...")
        self.root.update()

        try:
            cols = self.cols_var.get()
            rows = self.rows_var.get()
            block = self.block_var.get()
            enable_merge = self.enable_merge.get()
            merge_thresh = self.merge_threshold.get()

            # 1. 中值滤波去阴影
            img = self.current_image.convert('RGB')
            img = img.filter(ImageFilter.MedianFilter(3))

            # 2. 等比例缩放到目标网格内
            img.thumbnail((cols, rows), Image.Resampling.LANCZOS)

            # 3. 创建白色画布，居中粘贴
            canvas = Image.new('RGB', (cols, rows), (255, 255, 255))
            x_offset = (cols - img.width) // 2
            y_offset = (rows - img.height) // 2
            canvas.paste(img, (x_offset, y_offset))

            # 4. 掩码标记外部背景区域（图片四周填充的白色）
            mask = Image.new('L', (cols, rows), 0)
            draw_mask = ImageDraw.Draw(mask)
            draw_mask.rectangle([x_offset, y_offset, x_offset+img.width, y_offset+img.height], fill=255)

            # 5. 量化（使用原有颜色库和匹配函数）
            quantized, raw_counts = quantize_to_palette(canvas, self.color_rgbs)
            qpix = quantized.load()

            # 6. 剔除外部背景区域（标记为-1），并重新统计有效颜色
            effective_counts = {}
            for y in range(rows):
                for x in range(cols):
                    if mask.getpixel((x, y)) == 0:
                        qpix[x, y] = -1
                    else:
                        idx = qpix[x, y]
                        effective_counts[idx] = effective_counts.get(idx, 0) + 1

            total_pixels = sum(effective_counts.values())
            if total_pixels == 0:
                messagebox.showwarning("警告", "没有有效拼豆区域")
                return

            # 7. 颜色合并（可选）
            if enable_merge:
                merged_counts, merge_map = merge_small_colors(effective_counts, total_pixels, self.color_rgbs, merge_thresh)
                # 更新量化图像：将被合并的像素改为目标颜色索引
                for y in range(rows):
                    for x in range(cols):
                        old_idx = qpix[x, y]
                        if old_idx in merge_map:
                            qpix[x, y] = merge_map[old_idx]
                # 重新统计合并后的数量
                final_counts = {}
                for y in range(rows):
                    for x in range(cols):
                        idx = qpix[x, y]
                        if idx != -1:
                            final_counts[idx] = final_counts.get(idx, 0) + 1
            else:
                final_counts = effective_counts

            # 8. 颜色索引重新映射（仅实际用到的颜色，且合并后）
            used_old = sorted(final_counts.keys())
            self.old_to_new = {old: new for new, old in enumerate(used_old)}
            new_counts = {self.old_to_new[old]: cnt for old, cnt in final_counts.items()}
            self.stats = new_counts

            # 9. 生成图纸图像
            pattern = generate_pattern_image(quantized, self.color_rgbs, block, FONT_SIZE, self.old_to_new)
            self.pattern = pattern

            # 显示结果
            preview = pattern.copy()
            preview.thumbnail((400, 400))
            photo = ImageTk.PhotoImage(preview)
            self.res_label.config(image=photo, text="")
            self.res_label.image = photo

            self.update_stats_display()
            self.status_var.set(f"转换完成：{cols}x{rows} 网格，有效拼豆 {total_pixels} 颗，合并后颜色数 {len(self.stats)}")

        except Exception as e:
            messagebox.showerror("错误", str(e))
            self.status_var.set("转换失败")

    def update_stats_display(self):
        self.stats_text.delete(1.0, tk.END)
        if not self.stats:
            return
        total = sum(self.stats.values())
        self.stats_text.insert(tk.END, f"有效拼豆总数：{total}\n\n")
        for new_idx, count in sorted(self.stats.items()):
            # 找到对应的原始索引（用于获取颜色名称）
            for old, new in self.old_to_new.items():
                if new == new_idx:
                    name = self.color_names[old]
                    break
            else:
                name = "未知"
            self.stats_text.insert(tk.END, f"{new_idx}: {name} - {count} 个\n")

    def export(self):
        if self.pattern is None:
            messagebox.showwarning("警告", "没有可导出的图纸，请先开始转换")
            return
        path = filedialog.asksaveasfilename(
            title="保存图纸",
            defaultextension=".png",
            filetypes=[("PNG图片", "*.png"), ("JPEG图片", "*.jpg")]
        )
        if path:
            self.pattern.save(path)
            self.status_var.set(f"图片已导出: {os.path.basename(path)}")
            messagebox.showinfo("导出成功", f"图纸已保存至：{path}")


# ==================== 主程序 ====================
if __name__ == "__main__":
    # 确保输出文件夹存在
    if not os.path.exists(OUTPUT_FOLDER):
        os.makedirs(OUTPUT_FOLDER)
    root = tk.Tk()
    app = PerlerApp(root)
    root.mainloop()