/** Bộ sản phẩm Tiki thật (trích từ snapshot 15.652 SP của nhóm) dùng cho Phòng phối đồ 2D & Mặc thử AI.
 *  Mỗi món có ảnh sản phẩm thật từ Tiki CDN + ảnh dự phòng tách nền cục bộ khi offline.
 *  Khi backend trả `cutout_url` (PNG tách nền bởi rembg trên R2), giao diện tự ưu tiên dùng PNG tách nền.
 */

export type OutfitZone = 'overall' | 'upper' | 'lower' | 'shoes' | 'accessory'

export type StudioProduct = {
  id: string
  tikiId: number
  slot: string
  zone: OutfitZone
  name: string
  brand: string
  price: number
  colorLabel: string
  imageUrl: string
  cutoutImageUrl: string
  /** Ảnh đôi giày đã tách & căn thẳng 2 chiếc trái/phải để mang trực tiếp lên bàn chân ma-nơ-canh 2D. */
  onFootCutoutUrl?: string
  fallbackImageUrl: string
  /** Trọng tâm ngang (%) của vùng cổ/vai (24% trên cùng của PNG) để căn khớp trục giữa ma-nơ-canh. */
  topAnchorX?: number
}

export type StudioSlotGroup = {
  slot: string
  label: string
  zone: OutfitZone
  wearable: boolean
  candidates: StudioProduct[]
}

export type OutfitScenario = {
  id: string
  title: string
  occasion: string
  gender: 'female' | 'male'
  defaultBudget: number
  defaultMannequinId: string
  slots: StudioSlotGroup[]
}

function svgDataUri(svg: string): string {
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg.trim())}`
}

function dressSvg(primary: string, accent: string): string {
  return svgDataUri(`
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 220 300" fill="none">
      <path d="M74 34 L90 22 Q110 42 130 22 L146 34 L164 68 L142 82 L136 122 L176 266 Q110 282 44 266 L84 122 L78 82 L56 68 Z" fill="${primary}" stroke="#18181b" stroke-opacity="0.16" stroke-width="3"/>
      <path d="M84 122 Q110 132 136 122" stroke="${accent}" stroke-width="7" stroke-linecap="round"/>
    </svg>
  `)
}

function topSvg(primary: string, accent: string): string {
  return svgDataUri(`
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 220 200" fill="none">
      <path d="M68 28 L92 18 Q110 38 128 18 L152 28 L192 72 L166 96 L148 76 L148 178 L72 178 L72 76 L54 96 L28 72 Z" fill="${primary}" stroke="#18181b" stroke-opacity="0.16" stroke-width="3"/>
      <path d="M92 18 L110 56 L128 18" stroke="${accent}" stroke-width="4" stroke-linejoin="round"/>
    </svg>
  `)
}

function bottomSvg(primary: string, isSkirt = false): string {
  if (isSkirt) {
    return svgDataUri(`
      <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 220 210" fill="none">
        <path d="M66 24 L154 24 L182 184 Q110 198 38 184 Z" fill="${primary}" stroke="#18181b" stroke-opacity="0.16" stroke-width="3"/>
      </svg>
    `)
  }
  return svgDataUri(`
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 220 230" fill="none">
      <path d="M64 20 L156 20 L166 210 L122 210 L110 92 L98 210 L54 210 Z" fill="${primary}" stroke="#18181b" stroke-opacity="0.16" stroke-width="3"/>
    </svg>
  `)
}

function bagSvg(primary: string, accent: string): string {
  return svgDataUri(`
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 180 180" fill="none">
      <path d="M64 62 C64 28, 116 28, 116 62" stroke="${accent}" stroke-width="8" stroke-linecap="round"/>
      <rect x="34" y="60" width="112" height="92" rx="18" fill="${primary}" stroke="#18181b" stroke-opacity="0.16" stroke-width="3"/>
    </svg>
  `)
}

function shoeSvg(primary: string, accent: string): string {
  return svgDataUri(`
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 130" fill="none">
      <path d="M28 84 L52 38 L86 48 Q114 78 168 78 Q182 80 180 96 L28 96 Z" fill="${primary}" stroke="#18181b" stroke-opacity="0.16" stroke-width="3"/>
      <rect x="28" y="94" width="152" height="11" rx="5" fill="${accent}"/>
    </svg>
  `)
}

export const MANNEQUIN_BASE_IMAGES: Record<'female' | 'male', string> = {
  female: '/mannequins/female_mannequin.jpg',
  male: '/mannequins/male_mannequin.jpg',
}

export const OUTFIT_SCENARIOS: OutfitScenario[] = [
  {
    id: 'wedding-woman',
    title: 'Đi ăn cưới — Nữ',
    occasion: 'Sản phẩm thật từ catalog Tiki — phối trực tiếp lên ma-nơ-canh theo ngân sách',
    gender: 'female',
    defaultBudget: 1_100_000,
    defaultMannequinId: 'female_party_01',
    slots: [
      {
        slot: 'women_dresses',
        label: 'Váy dự tiệc',
        zone: 'overall',
        wearable: true,
        candidates: [
          {
            id: '0190a1b2-0000-7000-8000-000000001001',
            tikiId: 274245353,
            slot: 'women_dresses',
            zone: 'overall',
            name: 'Đầm dự tiệc Mina dáng xòe Taffta lụa',
            brand: 'Đầm váy Mina',
            price: 500_000,
            colorLabel: 'Đen lụa',
            imageUrl: 'https://salt.tikicdn.com/ts/product/bd/48/78/2adb0520b527a628fcd99dfb33188eac.jpg',
            cutoutImageUrl: '/cutouts/274245353.png',
            fallbackImageUrl: dressSvg('#27272a', '#b08968'),
            topAnchorX: 60.4,
          },
          {
            id: '0190a1b2-0000-7000-8000-000000001002',
            tikiId: 150761826,
            slot: 'women_dresses',
            zone: 'overall',
            name: 'Đầm dự tiệc Haint Boutique dáng xòe bẹt vai D425',
            brand: 'Haint Boutique',
            price: 299_000,
            colorLabel: 'Đỏ nổi bật',
            imageUrl: 'https://salt.tikicdn.com/ts/product/7d/81/3c/8223eb19ed8e526d20efdc6db9f7a8a9.jpg',
            cutoutImageUrl: '/cutouts/150761826.png',
            fallbackImageUrl: dressSvg('#dc2626', '#fff3f0'),
            topAnchorX: 56.5,
          },
          {
            id: '0190a1b2-0000-7000-8000-000000001003',
            tikiId: 27930432,
            slot: 'women_dresses',
            zone: 'overall',
            name: 'Đầm nữ dự tiệc tay sát nách Haint 88',
            brand: 'Haint Boutique',
            price: 250_000,
            colorLabel: 'Đỏ đô',
            imageUrl: 'https://salt.tikicdn.com/ts/product/88/5c/63/bebad36074baaaa822a506445abd238c.jpg',
            cutoutImageUrl: '/cutouts/27930432.png',
            fallbackImageUrl: dressSvg('#9f2b3d', '#f3d5b5'),
            topAnchorX: 37.2,
          },
          {
            id: '0190a1b2-0000-7000-8000-000000001004',
            tikiId: 70217648,
            slot: 'women_dresses',
            zone: 'overall',
            name: 'Đầm xòe công sở dự tiệc rút eo Hàn Quốc',
            brand: 'OEM',
            price: 199_000,
            colorLabel: 'Vàng nhạt',
            imageUrl: 'https://salt.tikicdn.com/ts/product/5e/9d/fe/56b02c927e9acc88083a0aea93dac0fe.png',
            cutoutImageUrl: '/cutouts/70217648.png',
            fallbackImageUrl: dressSvg('#d9c7b2', '#8c6d53'),
            topAnchorX: 44.2,
          },
        ],
      },
      {
        slot: 'women_shoes',
        label: 'Giày nữ',
        zone: 'shoes',
        wearable: false,
        candidates: [
          {
            id: '0190a1b2-0000-7000-8000-000000001101',
            tikiId: 109543521,
            slot: 'women_shoes',
            zone: 'shoes',
            name: 'Giày búp bê Hà Nam da bò đế xuồng 5cm',
            brand: 'HA NAM',
            price: 268_000,
            colorLabel: 'Đen da bò',
            imageUrl: 'https://salt.tikicdn.com/ts/product/71/9b/9f/7a529f31b860f5a84c382b3826ab1024.jpg',
            cutoutImageUrl: '/cutouts/109543521.png',
            onFootCutoutUrl: '/cutouts/109543521_feet.png',
            fallbackImageUrl: shoeSvg('#27272a', '#71717a'),
          },
          {
            id: '0190a1b2-0000-7000-8000-000000001102',
            tikiId: 8005161,
            slot: 'women_shoes',
            zone: 'shoes',
            name: 'Giày sandal nữ BIGGBEN da bò thật SDN0399',
            brand: 'BIGGBEN',
            price: 389_000,
            colorLabel: 'Nâu kem',
            imageUrl: 'https://salt.tikicdn.com/ts/product/8a/4d/6b/cd8c20c55ffa0a0ad6f8e37efee1a00c.jpg',
            cutoutImageUrl: '/cutouts/8005161.png',
            onFootCutoutUrl: '/cutouts/8005161_feet.png',
            fallbackImageUrl: shoeSvg('#c4a484', '#6f4e37'),
          },
          {
            id: '0190a1b2-0000-7000-8000-000000001103',
            tikiId: 203813336,
            slot: 'women_shoes',
            zone: 'shoes',
            name: 'Giày đế xuồng nữ BIGGBEN da bò cao 9 phân',
            brand: 'BIGGBEN',
            price: 439_000,
            colorLabel: 'Nâu da bò',
            imageUrl: 'https://salt.tikicdn.com/ts/product/49/b9/37/c58d987cf797b93a80947ea4c98d2baa.jpg',
            cutoutImageUrl: '/cutouts/203813336.png',
            onFootCutoutUrl: '/cutouts/203813336_feet.png',
            fallbackImageUrl: shoeSvg('#7c5c44', '#a1a1aa'),
          },
        ],
      },
      {
        slot: 'women_bags',
        label: 'Túi xách nữ',
        zone: 'accessory',
        wearable: false,
        candidates: [
          {
            id: '0190a1b2-0000-7000-8000-000000001201',
            tikiId: 145555826,
            slot: 'women_bags',
            zone: 'accessory',
            name: 'Túi xách da công sở Lata TX09',
            brand: 'Lata',
            price: 395_000,
            colorLabel: 'Nâu bò',
            imageUrl: 'https://salt.tikicdn.com/ts/product/cb/b9/f8/6e93ca33ba5d4d145b49f6e579c5a0ae.jpg',
            cutoutImageUrl: '/cutouts/145555826.png',
            fallbackImageUrl: bagSvg('#9a6343', '#f5e6d3'),
          },
          {
            id: '0190a1b2-0000-7000-8000-000000001202',
            tikiId: 202878752,
            slot: 'women_bags',
            zone: 'accessory',
            name: 'Túi xách da Yuumy Seasand YTX28',
            brand: 'YUUMY',
            price: 580_000,
            colorLabel: 'Đen sang trọng',
            imageUrl: 'https://salt.tikicdn.com/ts/product/5e/b8/27/3b1f6b4f265b01ea6d633114d04b750d.jpg',
            cutoutImageUrl: '/cutouts/202878752.png',
            fallbackImageUrl: bagSvg('#27272a', '#8c6d53'),
          },
          {
            id: '0190a1b2-0000-7000-8000-000000001203',
            tikiId: 159004219,
            slot: 'women_bags',
            zone: 'accessory',
            name: 'Túi vải Canvas UAG tối giản',
            brand: 'UAG',
            price: 200_000,
            colorLabel: 'Trắng ngà',
            imageUrl: 'https://salt.tikicdn.com/ts/product/e0/cc/78/5b5e9e987cf9784277ba9aeee3d3f239.jpg',
            cutoutImageUrl: '/cutouts/159004219.png',
            fallbackImageUrl: bagSvg('#efeae4', '#52525b'),
          },
        ],
      },
    ],
  },
  {
    id: 'office-woman',
    title: 'Công sở / Phỏng vấn — Nữ',
    occasion: 'Áo sơ mi phối chân váy công sở từ catalog Tiki — xem trực tiếp tỷ lệ lên dáng',
    gender: 'female',
    defaultBudget: 950_000,
    defaultMannequinId: 'female_office_01',
    slots: [
      {
        slot: 'women_shirts',
        label: 'Áo sơ mi nữ',
        zone: 'upper',
        wearable: true,
        candidates: [
          {
            id: '0190a1b2-0000-7000-8000-000000002001',
            tikiId: 15778666,
            slot: 'women_shirts',
            zone: 'upper',
            name: 'Áo sơ mi nữ viền Haint Boutique',
            brand: 'Haint Boutique',
            price: 249_000,
            colorLabel: 'Trắng viền đen',
            imageUrl: 'https://salt.tikicdn.com/ts/product/42/94/1f/22f993e87db4c91e22c54de80295a3dd.jpg',
            cutoutImageUrl: '/cutouts/15778666.png',
            fallbackImageUrl: topSvg('#f4f1ea', '#27272a'),
            topAnchorX: 47.5,
          },
          {
            id: '0190a1b2-0000-7000-8000-000000002002',
            tikiId: 18005285,
            slot: 'women_shirts',
            zone: 'upper',
            name: 'Áo sơ mi nữ tay dài cổ nút ngọc SSL1222',
            brand: 'Haint Boutique',
            price: 179_000,
            colorLabel: 'Trắng kem',
            imageUrl: 'https://salt.tikicdn.com/ts/product/e8/03/04/6eaa9bbaad86bdfaf7235efa5e7f23e4.jpg',
            cutoutImageUrl: '/cutouts/18005285.png',
            fallbackImageUrl: topSvg('#f8fafc', '#94a3b8'),
            topAnchorX: 50.2,
          },
        ],
      },
      {
        slot: 'women_skirts',
        label: 'Chân váy công sở',
        zone: 'lower',
        wearable: true,
        candidates: [
          {
            id: '0190a1b2-0000-7000-8000-000000002101',
            tikiId: 3647381,
            slot: 'women_skirts',
            zone: 'lower',
            name: 'Chân váy bút chì nữ Haint cv02',
            brand: 'Haint Boutique',
            price: 250_000,
            colorLabel: 'Đen công sở',
            imageUrl: 'https://salt.tikicdn.com/ts/product/f1/ba/7d/7ce4f5305ce620af181918588da3e538.jpg',
            cutoutImageUrl: '/cutouts/3647381.png',
            fallbackImageUrl: bottomSvg('#27272a', true),
            topAnchorX: 52.4,
          },
          {
            id: '0190a1b2-0000-7000-8000-000000002102',
            tikiId: 177971743,
            slot: 'women_skirts',
            zone: 'lower',
            name: 'Chân váy thun xẻ đen LAAS',
            brand: 'LAAS',
            price: 420_000,
            colorLabel: 'Đen xẻ tà',
            imageUrl: 'https://salt.tikicdn.com/ts/product/8e/fd/cc/7dfb036483543dba7073140f4c22a55c.jpg',
            cutoutImageUrl: '/cutouts/177971743.png',
            fallbackImageUrl: bottomSvg('#18181b', true),
            topAnchorX: 48.5,
          },
          {
            id: '0190a1b2-0000-7000-8000-000000002103',
            tikiId: 71077898,
            slot: 'women_skirts',
            zone: 'lower',
            name: 'Chân váy midi len qua gối Haint HB02',
            brand: 'Haint Boutique',
            price: 249_000,
            colorLabel: 'Nâu ấm',
            imageUrl: 'https://salt.tikicdn.com/ts/product/04/cc/1a/6fa5e7a63efa61f204795a9bc16eb848.jpg',
            cutoutImageUrl: '/cutouts/71077898.png',
            fallbackImageUrl: bottomSvg('#7c5c44', true),
            topAnchorX: 46.8,
          },
        ],
      },
      {
        slot: 'women_bags',
        label: 'Túi công sở',
        zone: 'accessory',
        wearable: false,
        candidates: [
          {
            id: '0190a1b2-0000-7000-8000-000000002201',
            tikiId: 145555826,
            slot: 'women_bags',
            zone: 'accessory',
            name: 'Túi xách da công sở Lata TX09',
            brand: 'Lata',
            price: 395_000,
            colorLabel: 'Nâu bò',
            imageUrl: 'https://salt.tikicdn.com/ts/product/cb/b9/f8/6e93ca33ba5d4d145b49f6e579c5a0ae.jpg',
            cutoutImageUrl: '/cutouts/145555826.png',
            fallbackImageUrl: bagSvg('#8c5638', '#e5c9a8'),
          },
          {
            id: '0190a1b2-0000-7000-8000-000000002202',
            tikiId: 202878752,
            slot: 'women_bags',
            zone: 'accessory',
            name: 'Túi xách da đựng laptop Yuumy YTX28',
            brand: 'YUUMY',
            price: 580_000,
            colorLabel: 'Đen sang trọng',
            imageUrl: 'https://salt.tikicdn.com/ts/product/5e/b8/27/3b1f6b4f265b01ea6d633114d04b750d.jpg',
            cutoutImageUrl: '/cutouts/202878752.png',
            fallbackImageUrl: bagSvg('#27272a', '#71717a'),
          },
        ],
      },
    ],
  },
  {
    id: 'formal-man',
    title: 'Dự tiệc / Công sở — Nam',
    occasion: 'Sơ mi, quần âu và giày da thật từ catalog Tiki ghép trực tiếp lên ma-nơ-canh nam',
    gender: 'male',
    defaultBudget: 1_900_000,
    defaultMannequinId: 'male_formal_01',
    slots: [
      {
        slot: 'men_shirts',
        label: 'Áo sơ mi nam',
        zone: 'upper',
        wearable: true,
        candidates: [
          {
            id: '0190a1b2-0000-7000-8000-000000003003',
            tikiId: 90024039,
            slot: 'men_shirts',
            zone: 'upper',
            name: 'Áo sơ mi trắng phối cổ xanh ALIGRO slimfit',
            brand: 'Aligro',
            price: 607_200,
            colorLabel: 'Trắng phối xanh',
            imageUrl: 'https://salt.tikicdn.com/ts/product/d4/e3/50/a63a38a7f7cb26afe705a2b02847f944.png',
            cutoutImageUrl: '/cutouts/90024039.png',
            fallbackImageUrl: topSvg('#e2e8f0', '#1e3a8a'),
            topAnchorX: 48.4,
          },
          {
            id: '0190a1b2-0000-7000-8000-000000003002',
            tikiId: 197675716,
            slot: 'men_shirts',
            zone: 'upper',
            name: 'Áo sơ mi nam dài tay màu đen May 10',
            brand: 'Garco 10',
            price: 295_000,
            colorLabel: 'Đen lịch lãm',
            imageUrl: 'https://salt.tikicdn.com/ts/product/88/cc/e7/4a7756b994077689dab6febe39df9f55.jpg',
            cutoutImageUrl: '/cutouts/197675716.png',
            fallbackImageUrl: topSvg('#27272a', '#71717a'),
            topAnchorX: 50.2,
          },
          {
            id: '0190a1b2-0000-7000-8000-000000003001',
            tikiId: 164017356,
            slot: 'men_shirts',
            zone: 'upper',
            name: 'Áo sơ mi nam trắng công sở ANTON AT205',
            brand: 'SOMIANTON',
            price: 425_000,
            colorLabel: 'Trắng kẻ sọc',
            imageUrl: 'https://salt.tikicdn.com/ts/product/af/7a/f0/89dabb09091953f791bf8ec0f41948f1.jpg',
            cutoutImageUrl: '/cutouts/164017356.png',
            fallbackImageUrl: topSvg('#f4f4f5', '#71717a'),
            topAnchorX: 41.7,
          },
        ],
      },
      {
        slot: 'men_trousers',
        label: 'Quần âu nam',
        zone: 'lower',
        wearable: true,
        candidates: [
          {
            id: '0190a1b2-0000-7000-8000-000000003101',
            tikiId: 272392288,
            slot: 'men_trousers',
            zone: 'lower',
            name: 'Quần tây nam 0Ply Novelty Regular fit xanh Navy',
            brand: 'Novelty',
            price: 479_000,
            colorLabel: 'Xanh Navy',
            imageUrl: 'https://salt.tikicdn.com/ts/product/bc/4e/10/bac0ede8f4093ef5cf53ffd59ed174c6.jpg',
            cutoutImageUrl: '/cutouts/272392288.png',
            fallbackImageUrl: bottomSvg('#1e293b', false),
            topAnchorX: 49.7,
          },
          {
            id: '0190a1b2-0000-7000-8000-000000003102',
            tikiId: 196202846,
            slot: 'men_trousers',
            zone: 'lower',
            name: 'Quần âu nam công sở kiểu dáng Hàn Quốc',
            brand: 'Hiền Trần BOUTIQUE',
            price: 350_000,
            colorLabel: 'Đen tối giản',
            imageUrl: 'https://salt.tikicdn.com/ts/product/c9/79/d6/1a43bc1a56a310c29c76a7a572e01227.jpg',
            cutoutImageUrl: '/cutouts/196202846.png',
            fallbackImageUrl: bottomSvg('#27272a', false),
            topAnchorX: 52.3,
          },
        ],
      },
      {
        slot: 'men_shoes',
        label: 'Giày tây nam',
        zone: 'shoes',
        wearable: false,
        candidates: [
          {
            id: '0190a1b2-0000-7000-8000-000000003201',
            tikiId: 134652690,
            slot: 'men_shoes',
            zone: 'shoes',
            name: 'Giày Oxford da bò Nappa Bụi Leather G101',
            brand: 'Bụi Leather',
            price: 812_000,
            colorLabel: 'Nâu da Nappa',
            imageUrl: 'https://salt.tikicdn.com/ts/product/cb/f5/93/0d17f00edf8fd9f5cd45204b5a2b3ff2.jpg',
            cutoutImageUrl: '/cutouts/134652690.png',
            onFootCutoutUrl: '/cutouts/134652690_feet.png',
            fallbackImageUrl: shoeSvg('#5c3a21', '#52525b'),
          },
          {
            id: '0190a1b2-0000-7000-8000-000000003202',
            tikiId: 134739207,
            slot: 'men_shoes',
            zone: 'shoes',
            name: 'Giày Oxford công sở da bò G103',
            brand: 'Bụi Leather',
            price: 812_000,
            colorLabel: 'Nâu cognac',
            imageUrl: 'https://salt.tikicdn.com/ts/product/bf/fb/c8/b5ff3ea5f8fc6c40276ace9b373b37e0.jpg',
            cutoutImageUrl: '/cutouts/134739207.png',
            onFootCutoutUrl: '/cutouts/134739207_feet.png',
            fallbackImageUrl: shoeSvg('#6b3e26', '#27272a'),
          },
        ],
      },
    ],
  },
]

export const DEFAULT_MANNEQUINS = [
  { id: 'female_party_01', name: 'Nữ — Dự tiệc / Thanh lịch', gender: 'female' as const, style: 'party', preview_url: '/mannequins/female_mannequin.jpg' },
  { id: 'female_office_01', name: 'Nữ — Công sở / Dạo phố', gender: 'female' as const, style: 'office', preview_url: '/mannequins/female_mannequin.jpg' },
  { id: 'male_formal_01', name: 'Nam — Lịch sự / Công sở', gender: 'male' as const, style: 'formal', preview_url: '/mannequins/male_mannequin.jpg' },
  { id: 'male_casual_01', name: 'Nam — Năng động / Thường ngày', gender: 'male' as const, style: 'casual', preview_url: '/mannequins/male_mannequin.jpg' },
]

export function formatVnd(amount: number): string {
  return `${new Intl.NumberFormat('vi-VN').format(Math.round(amount))}₫`
}
