"""Page-level summaries of the community medicine chapter in SRC-05 v1.0.

Page numbers refer to the one-based PDF, two pages ahead of the printed
numbers in this chapter. These are summaries of the source text.
"""

FACET_OCR = {
    434: {"Cam": "Cúm"},
    436: {"vị hoa bốc lên": "vị hỏa bốc lên"},
    438: {"hoa của can ddm bốc": "hỏa của can đởm bốc"},
    439: {"Hoả của can dém bốc": "Hỏa của can đởm bốc"},
    443: {"lao phối": "lao phổi", "Phé âm hư": "Phế âm hư"},
    451: {
        "Kiết ly": "Kiết lỵ", "Thấp nhiệt ly": "Thấp nhiệt lỵ", "Hàn thấp ly": "Hàn thấp lỵ",
        "mét ran": "mót rặn", "ia khó": "ỉa khó", "mủ trang": "mủ trắng",
        "dau đột lên": "đau dội lên", "mệt mỗi": "mệt mỏi",
    },
}

MEDICATION_OCR = {
    434: {"3. Cam": "3. Cúm"},
    451: {"Có sữa": "Cỏ sữa", "Cỏ man trầu": "Cỏ mần trầu",
          "Nha đảmtử": "Nha đảm tử", "V6 vối": "Vỏ vối", "Võ rụt": "Vỏ rụt"},
}


REFERENCE: dict[str, tuple[tuple[int, str], ...]] = {
    "Cảm mạo": (
        (
            433,
            "Giáo trình dùng từ cảm mạo cho chứng bệnh do cảm phải khí lục dâm của thời tiết "
            "và xếp cúm cùng mục, với điểm phân biệt là cúm có thể lây lan, khiến nhiều người "
            "mắc cùng lúc. Thể phong nhiệt được mô tả với sốt, sợ gió, đầu nặng, có mồ hôi, "
            "ho, đau họng và khát. Thể phong hàn có sợ lạnh nhiều, sốt vừa, đau đầu, "
            "không có mồ hôi, ho, ngứa cổ và không khát.",
        ),
        (
            434,
            "Tiểu mục thứ ba của Cảm mạo là Cúm. Sách mô tả sốt cao, đau đầu nhiều, "
            "đau nhức toàn thân, họng khô hoặc đau, ho, chảy nước mũi và có thể nôn.",
        ),
    ),
    "Đau đầu": (
        (
            436,
            "Giáo trình nêu đau đầu có thể do ngoại cảm hoặc nội thương và chia thành chứng thực "
            "và chứng hư. Chứng thực được giải thích phần lớn do can dương hoặc vị hỏa bốc lên, "
            "với cơn đau dữ dội, có thể như dùi đâm, kèm chóng mặt, bứt rứt, khô miệng "
            "hoặc buồn nôn. Chứng hư được giải thích phần lớn do khí huyết suy kém.",
        ),
        (
            437,
            "Ở chứng hư, cơn đau đến từ từ, lúc nặng lúc nhẹ, có thể tăng khi làm việc "
            "suy nghĩ nhiều. Các dấu hiệu đi kèm sách nêu là mệt mỏi, mất ngủ và thiếu máu.",
        ),
    ),
    "Mất ngủ": (
        (
            438,
            "Mục Mất ngủ thông báo có năm thể hoặc hoàn cảnh. Trường hợp tâm tỳ yếu được "
            "giải thích là thiếu huyết, có thể đi kèm hồi hộp, hay quên, mệt rũ và ăn kém. "
            "Phần điều trị ghi một mục Thuốc, trình bày các vị dưới dạng danh sách.",
        ),
        (
            439,
            "Ở phần tiếp theo của thể tâm tỳ yếu, phương pháp châm cứu được mô tả theo hướng "
            "châm bổ. Thể thận âm suy kém có mất ngủ, buồn bực, ù tai và đau lưng, với mục "
            "Thuốc và châm cứu theo phép bổ hoặc cứu ở một số huyệt, tả nhẹ ở huyệt khác. "
            "Thể hỏa của can đởm bốc có đầy tức ngực sườn, ợ hơi, dễ cáu và hay chiêm bao, "
            "với mục Thuốc và châm tả trong phần điều trị.",
        ),
        (
            440,
            "Thể vị khí không điều hòa có đầy tức vùng vị quản, chướng bụng và ợ hơi. "
            "Sách mô tả điều chỉnh chế độ ăn để dễ tiêu kết hợp châm cứu. Trường hợp thứ năm "
            "là mất ngủ khi cơ thể còn suy yếu sau khi khỏi bệnh. Sách xếp trường hợp này "
            "vào điều dưỡng trong thời gian hồi phục và ghi rằng trường hợp này không thành "
            "một thể riêng.",
        ),
    ),
    "Ho do ngoại cảm và ho do nội thương": (
        (
            442,
            "Giáo trình phân biệt ho do ngoại cảm với ho do nội thương. Ngoại cảm được "
            "giải thích là do phong hàn hoặc phong nhiệt. Phong hàn có sốt, sợ lạnh, đau đầu, "
            "ho đờm lỏng và ngạt mũi. Phong nhiệt có sốt, không sợ lạnh, khát và ho đờm vàng. "
            "Nội thương được giải thích là do phế âm hư hoặc do tỳ dương vận chuyển kém "
            "sinh nhiều đờm.",
        ),
        (
            443,
            "Hai thể ho do nội thương được mô tả là phế âm hư và tỳ dương hư. Phế âm hư "
            "có ho khan không đờm và họng khô đau. Tỳ dương hư có ho nhiều đờm, ho tăng "
            "khi gặp lạnh, ăn kém và tinh thần ủ rũ.",
        ),
    ),
    "Di tinh": (
        (
            444,
            "Giáo trình dùng tên di tinh cho mộng tinh và hoạt tinh. Mộng tinh là xuất tinh "
            "trong lúc ngủ có chiêm bao giao hợp. Sách xem mộng tinh thỉnh thoảng ở thanh niên "
            "là hiện tượng sinh lý và mô tả riêng trường hợp xảy ra thường xuyên kèm váng đầu, "
            "ù tai, đau lưng hoặc mệt mỏi. Hoạt tinh được mô tả là tự xuất tinh khi ngủ mà "
            "không có chiêm bao, trường hợp nặng có thể xảy ra lúc thức, với các dấu hiệu "
            "đi kèm như chóng mặt, giảm trí nhớ, đau lưng và chân tay mỏi.",
        ),
        (
            445,
            "Phần tiếp theo của thể hoạt tinh trình bày danh sách vị trong mục Thuốc. "
            "Phần cuối mục Di tinh có gợi ý đối chiếu với chứng thần kinh suy nhược của "
            "y học hiện đại theo cách liên hệ của giáo trình.",
        ),
    ),
    "Đau bụng": (
        (
            445,
            "Mục Đau bụng nêu nguyên nhân có thể liên quan đến tiêu hóa, lỵ, giun sán, "
            "viêm ruột hoặc kinh nguyệt. Phạm vi trình bày tập trung vào hàn tà tích trệ, "
            "thực tích, ứ huyết và can uất. Trang mở đầu ghi có năm thể. Tiểu mục hàn tà "
            "tích trệ mô tả đau dữ, thích chườm ấm, đại tiện lỏng và mạch trầm.",
        ),
        (
            446,
            "Thể thức ăn đình trệ có bụng chướng đầy, ấn đau, ợ chua và có thể đỡ sau "
            "đại tiện. Thể ứ huyết có đau dữ dội ở một chỗ cố định, có thể có khối cứng "
            "dưới bụng và phân đen. Thể can uất có đau thay đổi cả vị trí lẫn mức độ, "
            "có thể lan ra hai bên hông và sau lưng khi đau nặng.",
        ),
        (
            447,
            "Sau phần điều trị của thể can uất, sách chuyển sang phòng bệnh và gợi ý "
            "liên hệ với hội chứng đau bụng trong nội khoa, rồi bắt đầu mục Nôn mửa. "
            "Mục Đau bụng kết thúc sau bốn tiểu mục được trình bày.",
        ),
    ),
    "Nôn mửa": (
        (
            447,
            "Mục Nôn mửa nói về việc nôn ra thức ăn hoặc đồ uống. Sách nêu bốn nhóm nguyên "
            "nhân là vị hàn, vị nhiệt, thức ăn uống đình trệ và can khí ảnh hưởng đến vị. "
            "Thể vị hàn được mô tả với cảm giác lạnh, đau bụng âm ỉ, đi ngoài lỏng, "
            "không khát, sắc mặt nhợt và rêu lưỡi trắng.",
        ),
        (
            448,
            "Thể vị nhiệt có khát, lưỡi khô, táo bón, ăn vào nôn ngay, bứt rứt và tiểu ít "
            "mà đỏ. Thể do bội thực có bụng đầy tức, nôn ra thức ăn có mùi chua, táo bón "
            "và có khi nấc. Thể can khí phạm vị có tức vùng cơ hoành, bứt rứt, dễ giận, "
            "có người kèm nhức đầu và mắt đỏ.",
        ),
    ),
    "Táo bón": (
        (
            449,
            "Sách chia táo bón thành hai thể chính là thực nhiệt và hư nhược. Với thực nhiệt, "
            "sách mô tả bụng căng tức và đau khi ấn, nước tiểu vàng, miệng khô khát, ợ hơi và "
            "rêu lưỡi vàng dày. Phần Thuốc của thể này liệt kê các vị, không ghi tên riêng "
            "cho bài thuốc.",
        ),
        (
            450,
            "Phần điều trị tiếp theo của thực nhiệt ghi phép châm tả. Với hư nhược, sách mô tả "
            "bụng mềm, thích được xoa ấn, người suy yếu, ăn kém, xanh gầy và miệng khô. "
            "Phần điều trị của hư nhược ghi một danh sách vị dưới mục Thuốc, không có tên bài "
            "riêng, và nêu phép châm bổ, cứu.",
        ),
    ),
    "Kiết lỵ": (
        (
            450,
            "Giáo trình chia kiết lỵ thành hai loại chính là thấp nhiệt lỵ và hàn thấp lỵ. "
            "Phần nguyên nhân nêu thử thấp uất tích hoặc ăn uống không giữ gìn làm tổn thương "
            "tỳ vị, theo cách giải thích của y học cổ truyền.",
        ),
        (
            451,
            "Thấp nhiệt lỵ được mô tả với đau bụng, mót rặn, ban đầu còn có phân, sau "
            "ít phân kèm nhầy, máu hoặc mủ, có khi sốt. Hàn thấp lỵ được mô tả với đau bụng, "
            "mót rặn, đi ngoài khó, phân có nhầy và mủ trắng, lúc đầu ít sốt hoặc không sốt. "
            "Sách gợi ý đọc thêm về lỵ amíp và lỵ trực khuẩn.",
        ),
    ),
    "Đau dạ dày": (
        (
            452,
            "Sách gọi đau dạ dày là vị quản thống. Phần nguyên nhân nhắc đến ăn uống không "
            "điều độ, vị hư bị lạnh và can khí phạm vị. Mục ghi có ba thể, nhưng trang này "
            "chỉ triển khai hai tiểu mục. Ăn uống tích trệ có đầy đau vùng vị quản, ợ hơi và "
            "đau khi ăn, với phần Thuốc và châm cứu. Vị hư bị lạnh có đau vùng vị quản, "
            "sợ lạnh, mệt mỏi, nôn ra nước trong, ăn vào dễ chịu, với phần Thuốc. "
            "Cả hai mục Thuốc đều liệt kê các vị và không ghi tên bài riêng.",
        ),
        (
            453,
            "Phần tiếp theo của thể vị hư bị lạnh ghi phép châm bổ hoặc cứu. Sau đó sách "
            "chuyển sang mục Ỉa chảy. Mục Đau dạ dày kết thúc tại đây, chưa có mô tả triệu "
            "chứng, pháp trị hay bài thuốc riêng cho can khí phạm vị trong mục này.",
        ),
    ),
    "Ỉa chảy": (
        (
            453,
            "Giáo trình phân biệt ỉa chảy cấp tính và mạn tính. Ở nhóm cấp tính, hàn thấp "
            "có đau bụng liên miên, phân lỏng, cảm giác lạnh và không khát, còn thấp nhiệt "
            "có đau bụng, phân lỏng hôi, hậu môn nóng, sốt và khát. Sách giải thích nhóm "
            "mạn tính theo tỳ dương hư hoặc thận hư.",
        ),
        (
            454,
            "Nhóm ỉa chảy mạn tính gồm tỳ hư và thận dương hư. Tỳ hư được mô tả với tiêu "
            "chảy kéo dài, phân sống và bụng chướng đầy. Thận dương hư được mô tả với đi "
            "ngoài lỏng lúc gần sáng, đau bụng nhẹ, ớn lạnh, đau lưng và gầy dần.",
        ),
    ),
    "Phù thũng": (
        (
            455,
            "Theo cách giải thích của giáo trình, phù thũng là phù cục bộ hoặc toàn thân do "
            "chất nước ứ đọng khi chuyển hóa và bài tiết bị rối loạn. Sách chia thành hai "
            "dạng là dương thủy và âm thủy. Dương thủy thường được xếp vào chứng thực, phù "
            "khởi đầu ở mặt, mắt hoặc phần trên cơ thể rồi lan xuống, có thể kèm ghê rét, "
            "đau khớp và ho. Âm thủy thường được xếp vào chứng hư, với phù toàn thân, sắc mặt "
            "nhợt, bụng trướng, tiểu ít và chân tay lạnh.",
        ),
        (
            456,
            "Trang tiếp theo trình bày mục điều trị của âm thủy và gợi ý đọc thêm "
            "về hội chứng phù.",
        ),
    ),
    "Đau lưng": (
        (
            458,
            "Giáo trình chia đau lưng thành ba thể chính là do hàn thấp, do thận hư và "
            "sụn lưng. Thể hàn thấp có cảm giác nặng và lạnh ở vùng eo lưng, khó xoay trở, "
            "đau tăng vào ngày râm mát. Phần điều trị thể hàn thấp có mục Thuốc và châm cứu. "
            "Thể thận hư có lưng đau ê ẩm, lưng gối yếu, đau tăng khi làm việc và dễ chịu "
            "hơn khi nằm.",
        ),
        (
            459,
            "Phần điều trị của thể thận hư liệt kê vị thuốc dưới mục Thuốc. Thể sụn lưng "
            "được mô tả là đau nhức dữ dội, lưng khó xoay trở. Giáo trình ghi các biện pháp "
            "ngoài da và thủ thuật trong phần điều trị thể này, không ghi tên bài thuốc riêng.",
        ),
    ),
    "Đau khớp": (
        (
            459,
            "Giáo trình mô tả ba thể theo yếu tố trội là hành tý thiên về phong, thống tý "
            "thiên về hàn và trước tý thiên về thấp. Thể thứ tư là nhiệt tý, được sách "
            "mô tả là có thể hình thành khi bệnh kéo dài và các yếu tố này hóa nhiệt.",
        ),
        (
            460,
            "Hành tý có đau chuyển từ khớp này sang khớp khác, có thể kèm ghê rét và sốt. "
            "Trước tý có đau ở chỗ cố định, tê và nặng mình. Cả hai thể có mục Thuốc ghi "
            "các vị nhưng không ghi tên bài riêng. Ví dụ, mục Hành tý có dây đau xương "
            "và kê huyết đằng, còn mục Trước tý có ý dĩ và tỳ giải. Thống tý có đau dữ dội "
            "tại khớp cố định, tăng khi trời lạnh hoặc về đêm.",
        ),
        (
            461,
            "Phần điều trị của thống tý liệt kê vị dưới mục Thuốc, ví dụ quế chi và riềng. "
            "Nhiệt tý có khớp sưng đỏ, nóng đau, có thể kèm sốt và khát, đau tăng khi "
            "cử động. Mục Thuốc của nhiệt tý có các vị như lá tre và tầm gửi dâu. Cả hai "
            "mục Thuốc trên trang này đều không ghi tên bài riêng.",
        ),
    ),
    "Ho do nội thương": (
        (
            442,
            "Ở phần nguyên nhân của mục Ho, giáo trình giải thích ho do nội thương là do "
            "phế âm hư hoặc do tỳ dương vận chuyển kém làm sinh nhiều đờm.",
        ),
        (
            443,
            "Giáo trình trình bày hai thể ho do nội thương. Phế âm hư có ho khan, "
            "không đờm, họng khô đau, đôi khi ho ra máu và mạch sác. Tỳ dương hư có ho "
            "nhiều đờm, ho tăng khi gặp lạnh, ăn kém và tinh thần ủ rũ.",
        ),
    ),
    "Ho do nội thương thể phế âm hư": (
        (
            443,
            "Ở tiểu mục Phế âm hư thuộc Ho do nội thương, phần Điều trị có mục Thuốc "
            "ghi một danh sách vị và một mục Châm cứu. Trang này không ghi tên riêng "
            "cho bài thuốc và không nêu một pháp trị riêng bằng thuật ngữ.",
        ),
    ),
    "Phế âm hư - thành phần": (
        (
            443,
            "Rau má, vỏ rễ dâu, lá chanh, lá tre, quả dành dành và cam thảo dây. "
            "Sáu tên này thuộc mục Thuốc của thể Phế âm hư trong Ho do nội thương. "
            "Trang có hướng dẫn sắc và mô tả cách chia phần dùng khác nhau cho người lớn và trẻ em. "
            "Sách không ghi tên bài hoặc mục lưu ý và chống chỉ định riêng trên trang này.",
        ),
    ),
}
