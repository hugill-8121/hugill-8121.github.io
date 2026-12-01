# PQC 算法数学逻辑说明（FIPS 203 / 204 / 205）

对应源码 `src/basic/hc_crypto_mdl/crypto/pqc/`。每个算法按同一框架说明：

1. **密钥成分分类**：结构体字段中哪些是公钥参数、哪些是私钥参数、哪些只是为简化运算而缓存的预计算值
2. **私钥 ⇒ 公钥推导**：数学表达式
3. **签名/验签 或 封装/解封**：数学表达式 + 关键恒等式

记号约定：$\hat{A}$ 表示 NTT 域矩阵，$\circ$ 表示 NTT 域逐系数乘法，$H$ = SHA3-256，$G$ = SHA3-512，$H(x,l)$ = SHAKE256 输出 $l$ 字节，$\|$ 表示字节串拼接。

---

## 1. FIPS 203 — ML-KEM（密钥封装）

环 $R_q = \mathbb{Z}_q[X]/(X^{256}+1)$，$q = 3329$。结构体中 `t`/`m`/`s` **均存 NTT 域值**。

### 1.1 密钥成分分类（`st_hc_ml_kem_key`）

| 类别 | 字段 | 数学含义 |
|---|---|---|
| **公钥参数** | `rho` ($\rho$) | 矩阵种子，$\hat{A} = \mathrm{SampleNTT}(\rho)$ |
| | `t` ($\hat{t}$) | 公钥向量 $\hat{t} = \hat{A} \circ \hat{s} + \hat{e}$ |
| **私钥参数** | `s` ($\hat{s}$) | 秘密向量（NTT 域） |
| | `d`（→ `seedbuf[32:64]`） | 密钥派生种子：$G(d \,\|\, k)$ 决定 $\rho,\sigma$，进而决定整套加解密密钥 |
| | `z`（→ `seedbuf[0:32]`） | FO 失败替代秘密，仅解封装时用于隐式拒绝；与 $d$ 无关的独立随机数 |
| **预计算缓存** | `m` ($\hat{A}$) | 由 $\rho$ 展开，缓存避免每次 XOF 拒绝采样 |
| | `pkhash` | $H(ek)$，由公钥算出 |
| | `rho_pkhash` | $\rho \,\|\, H(ek)$ 拼接缓存，封装时反复使用 |

### 1.2 私钥 ⇒ 公钥

密钥生成种子为 $\mathrm{seed} = z \,\|\, d$（64 字节，$z$ 与 $d$ 各 32 字节）。**只有 $d$ 参与公私钥派生**，$z$ 独立随机、不进入任何公开量。

由种子派生公开矩阵与秘密向量：

$$
(\rho, \sigma) = G(d \,\|\, k) \quad \text{其中 } k = \mathrm{rank} \in \{2,3,4\}
$$

$$
\hat{A}_{i,j} = \mathrm{SampleNTT}(\rho \,\|\, j \,\|\, i) \quad \text{XOF 拒绝采样}
$$

$$
(\hat{s}, \hat{e}) = \mathrm{CBD}_{\eta_1}(\sigma \,\|\, N) \quad \text{中心二项分布，小系数}
$$

$$
\hat{t} = \hat{A} \circ \hat{s} + \hat{e} \quad \text{NTT 域矩阵乘向量}
$$

公私钥线格式：

$$
ek = \hat{t} \,\|\, \rho
$$

$$
dk = \hat{s} \,\|\, ek \,\|\, H(ek) \,\|\, z
$$

注意 $d$ 只能推算出公钥与 PKE 私钥部分；要**逐字节复现**同一私钥，必须同时提供 $z$（即 64 字节种子），故 $z$ 与 $d$ 一同保留在 `seedbuf` 中。

安全根基：已知 $(\hat{A}, \hat{t})$ 求 $\hat{s}$ 是 **Module-LWE** 困难问题（$\hat{e}$ 是小噪声，掩盖精确线性关系）。

### 1.3 封装（Encaps）

$$
m \xleftarrow{\$} \{0,1\}^{256}
$$

$$
(K, r) = G(m \,\|\, H(ek))
$$

$$
(\hat{y}, e_1, e_2) \leftarrow \mathrm{CBD}(r \,\|\, \text{计数器}) \quad \text{加密随机数由 } r \text{ 派生}
$$

$$
u = \mathrm{NTT}^{-1}(\hat{A}^{T} \circ \hat{y}) + e_1 \quad u \in R_q^k
$$

$$
v = \mathrm{NTT}^{-1}(\hat{t}^{T} \circ \hat{y}) + e_2 + \mu \quad \mu = \mathrm{Decompress}_1(m) \in \{0, \lceil q/2 \rfloor\}^{256}
$$

$$
c = \big(\mathrm{Compress}_{d_u}(u),\ \mathrm{Compress}_{d_v}(v)\big) \quad \text{密文}
$$

$$
K_{ss} = \mathrm{KDF}(K \,\|\, H(c)) \quad \text{共享秘密 32 字节}
$$

### 1.4 解封装（Decaps）与正确性

$$
m' = \mathrm{ByteDecode}_1\Big(\mathrm{Compress}_1\big(v - \mathrm{NTT}^{-1}(\hat{s}^{T} \circ \mathrm{NTT}(u))\big)\Big)
$$

$$
(K', r') = G(m' \,\|\, H(ek))
$$

$$
c' = \text{用 } r' \text{ 重加密 } m'
$$

$$
c' = c \;\Rightarrow\; K_{ss} = \mathrm{KDF}(K' \,\|\, H(c))
$$

$$
c' \neq c \;\Rightarrow\; K_{ss} = J(z \,\|\, c) \quad \text{隐式拒绝：输出伪随机值，不报错}
$$

**正确性等式**（为什么解密能还原 $m$）：

$$
v - s^{T} u = (t^{T} y + e_2 + \mu) - s^{T}(A^{T} y + e_1) = (As + e)^{T} y + e_2 + \mu - s^{T} A^{T} y - s^{T} e_1 = \mu + \big(e^{T} y + e_2 - s^{T} e_1\big)
$$

其中噪声项各系数 $\ll q/4$，故按 $\lfloor q/2 \rfloor$ 舍入即可恢复 $m$ 的每个比特。

### 1.5 算法参数（`st_hc_ml_kem_params`）

| 结构体字段 | 宏 | ML-KEM-512 | ML-KEM-768 | ML-KEM-1024 |
|---|---|---|---|---|
| `rank` | `ML_KEM_*_RANK` | 2 | 3 | 4 |
| `du` | `ML_KEM_*_DU` | 10 | 10 | 11 |
| `dv` | `ML_KEM_*_DV` | 4 | 4 | 5 |
| `bits` | `ML_KEM_*_BITS` | 512 | 768 | 1024 |
| `secbits` | `ML_KEM_*_SECBITS` | 128 | 192 | 256 |
| `security_category` | — | 1 | 3 | 5 |
| `pubkey_bytes` | `HC_ML_KEM_*_PUBLIC_KEY_BYTES` | 800 | 1184 | 1568 |
| `prvkey_bytes` | `HC_ML_KEM_*_PRIVATE_KEY_BYTES` | 1632 | 2400 | 3168 |
| `ctext_bytes` | `HC_ML_KEM_*_CIPHERTEXT_BYTES` | 768 | 1088 | 1568 |
| `vector_bytes` | `VECTOR_BYTES` | 768 | 1152 | 1536 |
| `u_vector_bytes` | `U_VECTOR_BYTES` | 640 | 960 | 1408 |

尺寸并非独立常数，全部由 $k, n=256, d_u, d_v$ 推出（`hc_ml_kem_params.c` 的宏定义）：

$$
\texttt{vector\_bytes} = \frac{12 \cdot 256}{8}\,k = 384k \quad \text{t̂ 或 ŝ 的无损编码}
$$

$$
\texttt{u\_vector\_bytes} = \frac{256}{8}\, d_u\, k = 32\,d_u k
$$

$$
\texttt{ctext\_bytes} = 32\,d_u k + 32\,d_v \quad \text{密文} = \mathrm{Compress}_{d_u}(u) \,\|\, \mathrm{Compress}_{d_v}(v)
$$

$$
\texttt{pubkey\_bytes} = 384k + 32 \quad ek = \hat{t} \,\|\, \rho
$$

$$
\texttt{prvkey\_bytes} = 2 \cdot \texttt{pubkey\_bytes} + 32 \quad dk = \hat{s} \,\|\, ek \,\|\, H(ek) \,\|\, z
$$

$$
\texttt{shared\_secret} = 32 \quad \text{(三档相同)}
$$

代入可验证：$384 \cdot 4 + 32 = 1568$（1024 公钥），$2 \cdot 1568 + 32 = 3168$（1024 私钥），$32 \cdot 11 \cdot 4 + 32 \cdot 5 = 1568$（1024 密文）。

补充：$\eta_1$ 仅 512 取 3，其余取 2；$\eta_2$ 恒为 2（`ML_KEM_*_ETA1/ETA2`，未放入结构体，由 CBD 采样在运算内部使用）；对应经典安全强度为 AES-128 / AES-192 / AES-256。

---

## 2. FIPS 204 — ML-DSA（数字签名）

环 $R_q = \mathbb{Z}_q[X]/(X^{256}+1)$，$q = 8380417 = 2^{23} - 2^{13} + 1$。`s1`/`s2`/`t0`/`t1` 为 `st_hc_vector`（$k$ 或 $l$ 个 256 次多项式）。

### 2.1 密钥成分分类（`st_hc_ml_dsa_key`）

| 类别 | 字段 | 数学含义 |
|---|---|---|
| **公钥参数** | `rho[32]` ($\rho$) | 矩阵种子，$\hat{A} = \mathrm{ExpandA}(\rho) \in R_q^{k \times l}$ |
| | `t1` ($t_1$) | $t$ 的高位：$t = t_1 \cdot 2^{13} + t_0$ |
| **私钥参数** | `seed` ($\xi$) | 32 字节种子，整套密钥由它派生 |
| | `K[32]` ($K$) | 签名随机性秘密（$\rho''$ 的种子） |
| | `s1`, `s2` ($s_1, s_2$) | 秘密向量，系数 $\in [-\eta, \eta]$ |
| | `t0` ($t_0$) | $t$ 的低位（验签靠它抵消舍入泄露） |
| **预计算缓存** | `tr[64]` | $\mathrm{tr} = H(pk)$，签名/验签第一步都要用 |

### 2.2 私钥 ⇒ 公钥

输入 $\xi$（32 字节）：

$$
(\rho, \rho', K) = H(\xi \,\|\, k \,\|\, l,\ 128)
$$

$$
\hat{A} = \mathrm{ExpandA}(\rho) \quad \text{直接生成于 NTT 域}
$$

$$
(s_1, s_2) = \mathrm{ExpandS}(\rho') \quad \text{系数} \in [-\eta, \eta],\ s_1 \in R^l,\ s_2 \in R^k
$$

$$
t = \mathrm{NTT}^{-1}\big(\hat{A} \circ \mathrm{NTT}(s_1)\big) + s_2 \quad t \in R^k
$$

$$
(t_1, t_0) = \mathrm{Power2Round}(t) \quad t = t_1 \cdot 2^{13} + t_0,\ t_0 \text{ 系数} \in (-2^{12}, 2^{12}]
$$

公私钥线格式：

$$
pk = \rho \,\|\, t_1
$$

$$
sk = \rho \,\|\, K \,\|\, \mathrm{tr} \,\|\, s_1 \,\|\, s_2 \,\|\, t_0 \quad \mathrm{tr} = H(pk)
$$

安全根基：已知 $(\hat{A}, t_1)$ 求 $(s_1, s_2)$ 是 **Module-LWE**；伪造签名归约到 **SelfTargetMSIS**。

### 2.3 签名（Fiat-Shamir + 拒绝采样）

$$
\mu = H(\mathrm{tr} \,\|\, M,\ 64)
$$

$$
\rho'' = H(K \,\|\, \mathrm{rnd} \,\|\, \mu,\ 64) \quad \text{rnd 随机/确定性}
$$

对 $\kappa = 0, 1, 2, \dots$ 循环：

$$
y = \mathrm{ExpandMask}(\rho'', \kappa) \quad \text{系数} \in (-\gamma_1, \gamma_1],\ y \in R^l
$$

$$
w = \mathrm{NTT}^{-1}\big(\hat{A} \circ \mathrm{NTT}(y)\big) = Ay \quad w \in R^k
$$

$$
(w_1, w_0) = \mathrm{Decompose}(w) \quad w = w_1 \cdot 2\gamma_2 + w_0,\ |w_0| \le \gamma_2
$$

$$
\tilde{c} = H(\mu \,\|\, \mathrm{w1Encode}(w_1),\ \lambda/4) \quad \text{32/48/64 字节}
$$

$$
c = \mathrm{SampleInBall}(\tilde{c}) \quad \text{恰 } \tau \text{ 个} \pm 1 \text{ 的稀疏多项式}
$$

$$
z = y + c\, s_1
$$

$$
r_0 = \mathrm{LowBits}(w - c\, s_2)
$$

拒绝条件一：

$$
\|z\|_\infty \ge \gamma_1 - \beta \quad \text{或} \quad \|r_0\|_\infty \ge \gamma_2 - \beta \;\Rightarrow\; \text{继续循环}
$$

hint 计算：

$$
h = \mathrm{MakeHint}\big({-c\, t_0},\ w - c\, s_2 + c\, t_0\big) \quad \text{记录跨界位置}
$$

拒绝条件二：

$$
\|c\, t_0\|_\infty \ge \gamma_2 \quad \text{或} \quad \mathrm{popcount}(h) > \omega \;\Rightarrow\; \text{继续循环}
$$

签名为：

$$
\sigma = \tilde{c} \,\|\, z \,\|\, h
$$

### 2.4 验签

$$
(\tilde{c}, z, h) = \text{解包 } \sigma, \quad \text{若 } \|z\|_\infty \ge \gamma_1 - \beta \text{ 拒绝}
$$

$$
\mu = H(H(pk) \,\|\, M,\ 64), \qquad c = \mathrm{SampleInBall}(\tilde{c})
$$

$$
w' = \mathrm{NTT}^{-1}\big(\hat{A} \circ \mathrm{NTT}(z) - c \cdot (t_1 \cdot 2^{13})\big)
$$

$$
w_1' = \mathrm{UseHint}(h, w')
$$

$$
\text{接受} \iff \tilde{c} = H\big(\mu \,\|\, \mathrm{w1Encode}(w_1'),\ \lambda/4\big)
$$

**正确性等式**（验签的 $w'$ 为什么等于签名端的 $w - c s_2 + c t_0$）：

$$
Az - c\, t_1 \cdot 2^{13} = A(y + c\, s_1) - c(t - t_0) = Ay + cAs_1 - c(As_1 + s_2) + c\, t_0 = Ay - c\, s_2 + c\, t_0
$$

$$
Ay = w \;\Rightarrow\; Az - c\, t_1 \cdot 2^{13} = w - c\, s_2 + c\, t_0
$$

$h$ 记录的正是 $w - c s_2 + c t_0$ 相对 $w$ 跨界的位置 ⇒ 验签端恢复的 $w_1'$ 与签名端 $w_1$ 相同 ⇒ $\tilde{c}$ 一致。

**私钥不泄露**：$z$ 经拒绝采样后分布与 $s_1$ 无关；hint 只暴露 $w_1$ 的进位信息而非 $t_0$ 本身（$\|c t_0\|_\infty < \gamma_2$ 的约束保证 hint 不携带 $t_0$ 有效信息）。

### 2.5 算法参数（`st_hc_ml_dsa_params`）

| 结构体字段 | 宏 | ML-DSA-44 | ML-DSA-65 | ML-DSA-87 |
|---|---|---|---|---|
| `k` | `ML_DSA_*_K` | 4 | 6 | 8 |
| `l` | `ML_DSA_*_L` | 4 | 5 | 7 |
| `eta` | `ML_DSA_*_ETA` | 2 | 4 | 2 |
| `tau` | `ML_DSA_*_TAU` | 39 | 49 | 60 |
| `beta` | `ML_DSA_*_BETA` | 78 | 196 | 120 |
| `omega` | `ML_DSA_*_OMEGA` | 80 | 55 | 75 |
| `gamma1` | `ML_DSA_GAMMA1_*` | $2^{17}$ | $2^{19}$ | $2^{19}$ |
| `gamma2` | `ML_DSA_GAMMA2_*` | $(q-1)/88 = 95232$ | $(q-1)/32 = 261888$ | $(q-1)/32 = 261888$ |
| `bit_strength` ($\lambda$) | `ML_DSA_*_LAMBDA` | 128 | 192 | 256 |
| `security_category` | — | 2 | 3 | 5 |
| `sk_len` | `ML_DSA_*_PRIV_LEN` | 2560 | 4032 | 4896 |
| `pk_len` | `ML_DSA_*_PUB_LEN` | 1312 | 1952 | 2592 |
| `sig_len` | `ML_DSA_*_SIG_LEN` | 2420 | 3309 | 4627 |

字段间的约束关系（与源码表项一致）：

$$
\beta = \tau \cdot \eta \quad \text{(78=39·2,\ 196=49·4,\ 120=60·2)}
$$

$$
\tilde{c} \text{ 长度} = \frac{\lambda}{4} \text{ 字节} \quad \text{(32 / 48 / 64)}
$$

$$
\gamma_2 = \frac{q-1}{88} \Rightarrow w_1 \text{ 占 6 bit} \qquad \gamma_2 = \frac{q-1}{32} \Rightarrow w_1 \text{ 占 4 bit}
$$

线格式尺寸可由打包位宽推出：

$$
pk = 32 + \frac{10 \cdot 256}{8}\,k = 32 + 320k
$$

$$
sk = 128 + \frac{b_\eta \cdot 256}{8}(l + k) + \frac{13 \cdot 256}{8}\,k \quad b_\eta = 3\ (\eta{=}2),\ 4\ (\eta{=}4)
$$

$$
sig = \frac{\lambda}{4} + \frac{b_z \cdot 256}{8}\,l + \omega + k \quad b_z = 18\ (\gamma_1{=}2^{17}),\ 20\ (\gamma_1{=}2^{19})
$$

其中 $sk$ 的 128 字节固定头为 $\rho \,\|\, K \,\|\, \mathrm{tr}$（32+32+64），`t1` 按 10 bit、`t0` 按 13 bit、`s1`/`s2` 按 $\eta$ 位宽打包；$sig$ 依次为 $\tilde{c}$、按 $b_z$ 位宽打包的 $z$、$\omega+k$ 字节的 hint 位图。

代入可验证：$32 + 320 \cdot 8 = 2592$（87 公钥），$128 + 96(7+8) + 416 \cdot 8 = 4896$（87 私钥），$64 + 640 \cdot 7 + 75 + 8 = 4627$（87 签名）。

对应的多项式容器描述符（`hc_ml_dsa_params.c` 的 `HC_ML_DSA_OBJ_*`）位宽：`A`/`s1`/`s2`/`t`/`t0`/`y`/`z`/`w` 均 23 bit，`t1` 10 bit，`w1` 6 bit(44)/4 bit(65,87)，`hint` 1 bit。

---

## 3. FIPS 205 — SLH-DSA（哈希签名）

纯哈希方案，无格运算。$n \in \{16, 24, 32\}$ 字节。

### 3.1 密钥成分分类（`st_hc_slh_dsa_key`）

| 类别 | 字段 | 数学含义 |
|---|---|---|
| **公钥参数** | `pk_seed` | 链/树哈希的公开域分离种子 |
| | `pk_root` | 超树顶层 XMSS 的根（公钥本体） |
| **私钥参数** | `sk_seed` | 派生全部 WOTS+/FORS 秘密元素 |
| | `sk_prf` | 生成签名随机数 $R$ 的 PRF 密钥 |
| **预计算缓存** | `adrs_func` | 地址操作函数表（按 `is_shake` 选定，非密钥材料） |
| | `hash_func` | 哈希函数表 $F/H/T_\ell/\mathrm{PRF}/\mathrm{PRF_{msg}}/\mathrm{H_{MSG}}$（按参数集选定） |

四个分量指针统一指向内嵌 `privbuf`，布局 $\mathrm{sk\_seed} \,\|\, \mathrm{sk\_prf} \,\|\, \mathrm{pk\_seed} \,\|\, \mathrm{pk\_root}$（即私钥线格式 $4n$ 字节）。

### 3.2 私钥 ⇒ 公钥

$$
\mathrm{sk}_i = \mathrm{PRF}(\mathrm{pk\_seed},\ \mathrm{sk\_seed},\ \mathrm{ADRS}(\text{叶 } i)) \quad \text{每个秘密元素由种子+地址派生}
$$

$$
\mathrm{pk}_i = \mathrm{chain}^{w-1}(\mathrm{sk}_i) \quad \text{WOTS+ 链：} F \text{ 迭代 } w-1 \text{ 次}
$$

$$
\mathrm{root}_{\text{XMSS}} = \mathrm{Merkle}\big(\{\mathrm{pk}_i\}_{i=0}^{2^{h'}-1}\big) \quad \text{每层 } 2^{h'} \text{ 片叶}
$$

$$
\mathrm{pk\_root} = \mathrm{HT\_PKgen}(\mathrm{sk\_seed},\ \mathrm{pk\_seed}) \quad \text{顶层（第 } d-1 \text{ 层）XMSS 树的根}
$$

单向性保证：知道 `pk_root` 无法逆推 `sk_seed`（哈希原像抗性）。

### 3.3 签名

$$
R = \mathrm{PRF_{msg}}(\mathrm{sk\_prf},\ \mathrm{opt\_rand},\ M) \quad n \text{ 字节随机化因子}
$$

$$
\mathrm{digest} = \mathrm{H_{MSG}}(R,\ \mathrm{pk\_seed},\ \mathrm{pk\_root},\ M) \quad m \text{ 字节}
$$

$$
\mathrm{digest} = md \,\|\, idx_{tree} \,\|\, idx_{leaf} \quad \text{按位切分：FORS 消息 / 选树 / 选叶}
$$

第一层，FORS 签消息摘要：

$$
\sigma_{FORS} = \big\{\ (\mathrm{fors\_sk}_j,\ \mathrm{auth}_j)\ \big\}_{j=0}^{k-1}
$$

$$
PK_{FORS} = T_k\Big(\big\|_{j=0}^{k-1} \mathrm{root}_j\Big)
$$

第二层，超树自底向上签 FORS 公钥：

$$
\sigma_{XMSS}^{(\ell)} = \mathrm{WOTS\text{+}sign}\big(\mathrm{node}_\ell,\ \mathrm{sk\_seed},\ \mathrm{ADRS}(\ell, idx)\big) \,\|\, \mathrm{auth}_\ell
$$

$$
\mathrm{node}_{\ell+1} = \mathrm{Merkle重建}\big(\mathrm{WOTS\text{+}pk},\ \mathrm{auth}_\ell\big), \quad \ell = 0, \dots, d-1
$$

$$
\mathrm{node}_0 = PK_{FORS}
$$

完整签名：

$$
\sigma = R \,\|\, \sigma_{FORS} \,\|\, \sigma_{XMSS}^{(0)} \,\|\, \cdots \,\|\, \sigma_{XMSS}^{(d-1)}
$$

### 3.4 验签

$$
(R, \sigma_{FORS}, \sigma_{HT}) = \text{解包 } \sigma
$$

$$
(md, idx_{tree}, idx_{leaf}) = \mathrm{H_{MSG}}(R, \mathrm{pk\_seed}, \mathrm{pk\_root}, M) \text{ 切分}
$$

由 FORS 签名重建 FORS 公钥（不依赖任何秘密）：

$$
\mathrm{root}_j' = \mathrm{Merkle重建}\big(\mathrm{chain}^{\,\cdot}(\mathrm{fors\_sk}_j),\ \mathrm{auth}_j\big)
$$

$$
PK_{FORS}' = T_k\Big(\big\|_{j=0}^{k-1} \mathrm{root}_j'\Big)
$$

逐层向上重建：

$$
\mathrm{wots\_pk}' = \mathrm{chain}^{\text{剩余段}}\big(\sigma_{WOTS}^{(\ell)}\big)
$$

$$
\mathrm{node}_{\ell+1}' = \mathrm{Merkle重建}\big(\mathrm{wots\_pk}',\ \mathrm{auth}_\ell\big)
$$

$$
\text{接受} \iff \mathrm{node}_d' = \mathrm{pk\_root}
$$

**为什么有效**：签名 = 若干"链中间值 + Merkle 认证路径"。链函数 $F$ 单向，验签者只能**向前**走完剩余链程；不知 `sk_seed` 就无法给出位于正确链上的中间值（抗伪造归约到哈希二次原像抗性）。每次签名消耗一个 $(idx_{tree}, idx_{leaf})$ 叶索引，重复索引签不同消息会泄露中间值，故要求 $2^h$ 足够大（$h = 63 \sim 68$）。

### 3.5 算法参数（`st_hc_slh_dsa_params`）

每个参数集同名覆盖 SHA2 与 SHAKE 两个族（仅 `is_shake` 与哈希原语不同，其余字段完全一致，见 `hc_slh_dsa_params.c` 的两条表项）：

| 结构体字段 | 宏 | 128s | 128f | 192s | 192f | 256s | 256f |
|---|---|---|---|---|---|---|---|
| `is_shake` | — | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 |
| `n` | `HC_SLH_DSA_*_N` | 16 | 16 | 24 | 24 | 32 | 32 |
| `h` | `HC_SLH_DSA_*_H` | 63 | 66 | 63 | 66 | 64 | 68 |
| `d` | `HC_SLH_DSA_*_D` | 7 | 22 | 7 | 22 | 8 | 17 |
| `hm` ($h'$) | `HC_SLH_DSA_*_H_DASH` | 9 | 3 | 9 | 3 | 8 | 4 |
| `a` | `HC_SLH_DSA_*_A` | 12 | 6 | 14 | 8 | 14 | 9 |
| `k` | `HC_SLH_DSA_*_K` | 14 | 33 | 17 | 33 | 22 | 35 |
| `m` | `HC_SLH_DSA_*_M` | 30 | 34 | 39 | 42 | 47 | 49 |
| `security_category` | — | 1 | 1 | 3 | 3 | 5 | 5 |
| `pk_len` | `HC_SLH_DSA_*_PUB_BYTES` | 32 | 32 | 48 | 48 | 64 | 64 |
| `sig_len` | `HC_SLH_DSA_*_SIG_BYTES` | 7856 | 17088 | 16224 | 35664 | 29792 | 49856 |

`hm` 在源码中由 `h = d * hm` 反推得出（宏 `HC_SLH_DSA_*_H` 直接展开为 `D * H_DASH`），所以表中 `h` 恒满足：

$$
h = d \cdot h'
$$

WOTS+ 固定 $w = 16$（`lgw = 4`），链长与 $n$ 相关：

$$
\ell = 2n + 3 \quad \text{（} 2n \text{ 个消息块} + 3 \text{ 个校验和块）} \Rightarrow 35\ (n{=}16),\ 51\ (n{=}24),\ 67\ (n{=}32)
$$

密钥与签名尺寸：

$$
pk = 2n, \qquad sk = 4n
$$

$$
m = \left\lceil \frac{k\,a}{8} \right\rceil + \left\lceil \frac{h - h'}{8} \right\rceil + \left\lceil \frac{h'}{8} \right\rceil \quad \text{（FORS 消息比特 + 树索引 + 叶索引）}
$$

$$
sig = n + k\,(a+1)\,n + d\,(\ell + h')\,n
$$

即 $R$ + FORS 部分（$k$ 棵树各 $a$ 个认证节点 + 1 个叶秘密）+ 超树部分（每层 1 个 WOTS+ 签名 $\ell n$ + $h'$ 个认证节点）。

代入可验证：$16 + 14 \cdot 13 \cdot 16 + 7 \cdot (35+9) \cdot 16 = 16 + 2912 + 4928 = 7856$（128s 签名）；$32 + 35 \cdot 10 \cdot 32 + 17 \cdot (67+4) \cdot 32 = 32 + 11200 + 38624 = 49856$（256f 签名）。

$m$ 的取整验证（128s）：$\lceil 14 \cdot 12/8 \rceil = 21$，$\lceil (63-9)/8 \rceil = 7$，$\lceil 9/8 \rceil = 2$，合计 30。

---

## 4. 三种算法的关系速览

| 算法 | 私钥种子 | 公钥推导 | 安全假设 |
|---|---|---|---|
| ML-KEM | $z \,\|\, d$ | $\hat{t} = \hat{A}\hat{s} + \hat{e},\ ek = \hat{t} \,\|\, \rho$ | Module-LWE |
| ML-DSA | $\xi$ | $t = As_1 + s_2,\ pk = \rho \,\|\, t_1$ | Module-LWE + SelfTargetMSIS |
| SLH-DSA | $\mathrm{sk\_seed}$ | $\mathrm{pk\_root} = \text{Merkle}(\text{WOTS+链顶})$ | 哈希（二次）原像抗性 |
