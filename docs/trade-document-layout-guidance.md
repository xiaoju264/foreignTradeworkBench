# 外贸单证内置模板调研与设计依据

本说明记录 V1.2.1 五类单证的版式选择和字段依据，适用于贸易公司日常报价、订单确认、合同签订和出运。每类提供专业商务版与简洁实务版。

## 一、国际单证版式怎样标准化

UN/CEFACT 的《联合国贸易单证格式样本》（UN Layout Key，Recommendation 1）提供统一的贸易单证排版框架。其核心是把相同业务数据放在相对一致的信息区域，从统一的业务资料生成不同单证。Recommendation 6 对国际贸易商业发票进一步提供了版式和数据项建议，将交易当事人、运输条件、商品及金额、附加费用和认证信息组织在明确的数据区。

因此，PI 和 CI 在头部及交易信息区可以保持相近的排列，PL 的货物区则应围绕包装、件数和重量组织。各国家和地区的海关要求、客户约定、信用证以及运输方式可能增加特殊信息。

**参考资料**

- [UNECE Recommendation 1：贸易单证格式样本及应用指南](https://unece.org/info/Trade/CEFACT/pub/2396)
- [UNECE Recommendation 6：国际贸易发票版式](https://unece.org/fileadmin/DAM/cefact/recommendations/rec06/rec06_ecetrd148.pdf)
- [UNECE Recommendation 6 修订附件：发票数据项](https://unece.org/sites/default/files/2023-09/Rec06-ECE_TRADE_C_CEFACT_2010_08E_Rev1.pdf)
- [中国海关货物申报办事指南](https://online.customs.gov.cn/static/pages/guides/000629002001/000629002001.html)

## 二、按用途设计的模板

| 单证 | 业务阶段 | 核心信息区 | 两种版式 |
| --- | --- | --- | --- |
| QT 报价单 | 询价和报价 | 报价对象、商品图片及描述、规格、MOQ、阶梯价格、数量单价及合计、有效期、交期、付款及交货条件 | 商务版以公司和报价识别区开头，产品区采用分隔线；实务版采用紧凑表格，适合打印 |
| PI 形式发票 | 订单洽谈和付款安排 | 双方资料、编号日期、订单参考、币种及贸易条款、预计出运、货物及金额、可选收款信息、签字区 | 商务版突出金额和付款信息；实务版保留相同交易内容，以低墨量样式呈现 |
| SC 销售合同 | 双方确认交易约定 | 合同编号、卖方买方、标的物、价款、交付、付款、质量、包装、检验、单据、违约、不可抗力、法律及争议解决条款、双方签章 | 两版使用合同分区和双方签署区；长条款按 Excel 行高拆分，条款内容由业务人员录入 |
| CI 商业发票 | 实际出运和清关 | 出口商、买方、收货人、发票和订单参考、运输及成交条件、货物描述、HS Code、原产国、数量、单价金额、净重、费用及总额，可选税号、进口申报人和声明 | 参考对齐单证布局，以左侧当事人与右侧发票标识组织信息；实务版便于打印 |
| PL 装箱单 | 装箱、运输和查验 | 发货人、收货人、关联商业发票、运输与唛头、箱号、包装类型、件数、每箱数量、总数量、单位、净毛重、箱规、体积及合计 | A4 横向布局，商务版加深表头、实务版使用细边框，保留完整物流数据 |

**参考资料**

- [美国商务部国际贸易管理局：报价与形式发票](https://beta.trade.gov/article?id=Quotations-and-Pro-Forma-Invoices)
- [美国商务部国际贸易管理局：商业发票](https://www.trade.gov/commercial-invoice)
- [美国商务部国际贸易管理局：出口装箱单](https://www.trade.gov/packing-list)
- [DHL 商业发票指南及示例](https://www.dhl.com/discover/en-us/global-logistics-advice/essential-guides/how-to-prepare-a-commercial-invoice)
- [UPS 中国：通关及运输单证说明](https://www.ups.com/cn/en/supplychain/logistics-solutions/customs-brokerage/customs-clearance-guide)
- [ICC 国际货物买卖合同范本目录](https://2go.iccwbo.org/explore-our-products/ebooks/international-trade/negotiating-international-commercial-contracts/icc-model-contract-international-sale-manufactured-goods-ebook-2.html)
- [ITC 国际贸易中心：国际货物买卖合同示例章节](https://www.intracen.org/file/modelcontractspdf-0)
- [ICC Incoterms® 2020 约定方式及适用范围](https://library.iccwbo.org/content/tfb/BOOKS/BK_0049/BK_0049_03_Introduction.htm)

## 三、实施规则

1. 五种单证共享业务资料、商品和金额计算。PI、CI、PL、QT、SC 各自保留编号；PL 直接显示对应 CI 号。
2. 可选税号、进口申报人、运输参考及声明在相关数据为空时隐藏。合同的特别约定由双方提供；收款信息在实际付款前应核实。未设定固定违约比例、争议解决机构或默认签章。
3. 货物数量按照计量单位汇总，金额按币种精度计算。PL 包装数据采用每一行对应货物或包装组的实际合计；箱号重叠会触发混装、重复统计提示，由业务人员核对后确认。多品种混装时需记录真实的箱内分配和装箱汇总。
4. 专业版和实务版均采用可编辑单元格及 Excel 公式。使用内置模板后仍可复制、编辑、添加 Logo 或水印，也可按客户原始模板重新定义布局。
5. 语言包覆盖全部新增的内置标签，同时商品描述与合同条款可按语言维护。默认版式是一般性参考，目的国、客户、银行和承运人另有明确要求时选择或编辑相应模板。
