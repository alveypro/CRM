<template>
  <div class="page">
    <header class="hero">
      <div>
        <p class="eyebrow">Xinnai After-Sales CRM</p>
        <h1>{{ t("title") }}</h1>
        <p class="sub">{{ t("subtitle") }}</p>
        <div class="lang">
          <span>{{ t("language") }}</span>
          <select v-model="lang" @change="setLang(lang)">
            <option value="zh-CN">中文</option>
            <option value="en-US">English</option>
          </select>
        </div>
      </div>
      <div class="summary">
        <div class="stat">
          <span class="label">今日新增</span>
          <strong>{{ stats.today }}</strong>
        </div>
        <div class="stat">
          <span class="label">处理中</span>
          <strong>{{ stats.inProgress }}</strong>
        </div>
        <div class="stat">
          <span class="label">已关闭</span>
          <strong>{{ stats.closed }}</strong>
        </div>
      </div>
    </header>

    <main class="workspace">
      <aside class="card sidebar">
        <h2>功能导航</h2>
        <div class="menu-groups">
          <div v-for="group in panelGroups" :key="group.key" class="menu-group">
            <button type="button" class="group-toggle" @click="toggleGroup(group.key)">
              <span>{{ group.label }}</span>
              <span>{{ isGroupCollapsed(group.key) ? "展开" : "收起" }}</span>
            </button>
            <div v-show="!isGroupCollapsed(group.key)" class="menu-list">
              <button
                v-for="item in group.items"
                :key="item.key"
                type="button"
                class="menu-item"
                :class="{ active: activePanel === item.key }"
                @click="openPanel(item.key)"
              >
                {{ item.label }}
              </button>
            </div>
          </div>
        </div>
        <template v-if="showWorkOrderSidebar">
          <h3>工单队列</h3>
          <div class="queue-filters">
            <button type="button" class="queue-item" :class="{ active: workOrderQueue === 'all' }" @click="workOrderQueue = 'all'">
              全部 <span>{{ queueStats.all }}</span>
            </button>
            <button type="button" class="queue-item" :class="{ active: workOrderQueue === 'unassigned' }" @click="workOrderQueue = 'unassigned'">
              未分配 <span>{{ queueStats.unassigned }}</span>
            </button>
            <button type="button" class="queue-item" :class="{ active: workOrderQueue === 'processing' }" @click="workOrderQueue = 'processing'">
              处理中 <span>{{ queueStats.processing }}</span>
            </button>
            <button type="button" class="queue-item" :class="{ active: workOrderQueue === 'overdue' }" @click="workOrderQueue = 'overdue'">
              超时 <span>{{ queueStats.overdue }}</span>
            </button>
            <button type="button" class="queue-item" :class="{ active: workOrderQueue === 'closed' }" @click="workOrderQueue = 'closed'">
              已关闭 <span>{{ queueStats.closed }}</span>
            </button>
          </div>
          <h3>工单排序</h3>
          <label>
            搜索工单
            <input v-model="workOrderSearch" placeholder="工单号/设备SN/联系人" />
          </label>
          <label>
            排序方式
            <select v-model="workOrderSort">
              <option value="latest">最新创建优先</option>
              <option value="oldest">最早创建优先</option>
              <option value="status">按状态分组</option>
            </select>
          </label>
          <div class="side-list">
            <button
              v-for="item in sortedWorkOrders"
              :key="item.id"
              type="button"
              class="side-item"
              :class="{ active: selectedWorkOrder?.id === item.id }"
              @click="selectWorkOrder(item)"
            >
              <span class="side-main">{{ item.work_order_no }}</span>
              <span class="side-sub">{{ item.contact_name || "未填写联系人" }}</span>
              <span class="tag" :class="statusClass(item.status)">
                {{ statusLabel(item.status) }}
              </span>
            </button>
          </div>
        </template>
      </aside>

      <div class="content-column">
      <section class="card" v-if="activePanel === 'login'">
        <h2>登录</h2>
        <form class="form" @submit.prevent="login">
          <label>
            用户名
            <input v-model="authForm.username" />
          </label>
          <label>
            密码
            <input v-model="authForm.password" type="password" />
          </label>
          <button type="submit">登录</button>
          <button type="button" @click="logout">退出</button>
          <p v-if="authError" class="error">{{ authError }}</p>
          <p v-if="authInfo" class="muted">{{ authInfo }}</p>
        </form>
      </section>

      <section class="card" v-if="isAdmin && activePanel === 'import'">
        <h2>数据导出 / 导入</h2>
        <div class="download">
          <a href="/templates/agents_template.csv" download>代理商导入模板</a>
          <a href="/templates/customers_template.csv" download>客户导入模板</a>
          <a href="/templates/devices_template.csv" download>设备导入模板</a>
          <a href="/templates/work_orders_template.csv" download>工单导入模板</a>
        </div>

        <button type="button" @click="exportWorkOrders">
          {{ t("export") }}
        </button>
      
        <div class="import">
          <h3>批量导入</h3>
          <label>
            代理商CSV
            <input type="file" @change="onFileChange($event, 'agents')" />
            <button type="button" @click="uploadCsv('agents')">上传</button>
          </label>
          <label>
            客户CSV
            <input type="file" @change="onFileChange($event, 'customers')" />
            <button type="button" @click="uploadCsv('customers')">上传</button>
          </label>
          <label>
            设备CSV
            <input type="file" @change="onFileChange($event, 'devices')" />
            <button type="button" @click="uploadCsv('devices')">上传</button>
          </label>
          <label>
            工单CSV
            <input type="file" @change="onFileChange($event, 'work-orders')" />
            <button type="button" @click="uploadCsv('work-orders')">上传</button>
          </label>
          <p v-if="importMessage" class="muted">{{ importMessage }}</p>
          <button v-if="importErrors.length" type="button" @click="exportImportErrors">
            导出错误CSV
          </button>

          <div v-if="importErrors.length" class="table">
            <div class="row head">
              <span>行号</span>
              <span>错误</span>
              <span>数据</span>
              <span>说明</span>
            </div>
            <div v-for="item in importErrors" :key="item.row" class="row">
              <span>{{ item.row }}</span>
              <span>{{ item.error }}</span>
              <span>{{ item.data?.name || item.data?.sn || '-' }}</span>
              <span>{{ JSON.stringify(item.data).slice(0, 60) }}</span>
            </div>
          </div>

        </div>
</section>

      <section class="card" v-if="isAdmin && activePanel === 'agents'">
        <h2>代理商建档</h2>
        <form class="form" @submit.prevent="createAgent">
          <label>
            代理商名称
            <input v-model="agentForm.name" placeholder="代理商名称" />
          </label>
          <label>
            状态
            <select v-model="agentForm.status">
              <option value="active">有效</option>
              <option value="suspended">暂停</option>
            </select>
          </label>
          <label>
            国家
            <input v-model="agentForm.country" placeholder="中国" />
          </label>
          <label>
            省市地区
            <input v-model="agentForm.region" placeholder="地区" />
          </label>
          <button type="submit">创建代理商</button>
          <p v-if="agentError" class="error">{{ agentError }}</p>
        </form>
        <label>
          搜索代理商
          <input v-model="agentSearch" placeholder="名称/地区" />
        </label>

      
        <div class="table">
          <div class="row head">
            <span>ID</span>
            <span>名称</span>
            <span>状态</span>
            <span>地区</span>
          </div>
          <div v-for="item in filteredAgents()" :key="item.id" class="row">
            <span>{{ item.id }}</span>
            <span>{{ item.name }}</span>
            <span>{{ item.status }}</span>
            <span>{{ item.region }}</span>
          </div>
        </div>
</section>

      <section class="card" v-if="isAdmin && activePanel === 'customers'">
        <h2>客户建档</h2>
        <form class="form" @submit.prevent="createCustomer">
          <label>
            客户名称
            <input v-model="customerForm.name" placeholder="客户名称" />
          </label>
          <label>
            客户类型
            <select v-model="customerForm.customer_type">
              <option value="terminal">终端客户</option>
              <option value="agent">代理商</option>
            </select>
          </label>
          <label>
            联系人
            <input v-model="customerForm.contact_name" placeholder="联系人" />
          </label>
          <label>
            联系电话
            <input v-model="customerForm.contact_phone" placeholder="电话" />
          </label>
          <label>
            联系邮箱
            <input v-model="customerForm.contact_email" placeholder="邮箱" />
          </label>
          <label>
            国家
            <input v-model="customerForm.country" placeholder="中国" />
          </label>
          <label>
            地区
            <input v-model="customerForm.region" placeholder="地区" />
          </label>
          <label>
            归属代理商ID
            <input v-model="customerForm.agent" placeholder="代理商ID" />
          </label>
          <button type="submit">创建客户</button>
          <p v-if="customerError" class="error">{{ customerError }}</p>
        </form>
        <label>
          搜索客户
          <input v-model="customerSearch" placeholder="名称/联系人" />
        </label>

      
        <div class="table">
          <div class="row head">
            <span>ID</span>
            <span>名称</span>
            <span>类型</span>
            <span>代理商</span>
          </div>
          <div v-for="item in filteredCustomers()" :key="item.id" class="row">
            <span>{{ item.id }}</span>
            <span>{{ item.name }}</span>
            <span>{{ item.customer_type }}</span>
            <span>{{ item.agent || "-" }}</span>
          </div>
        </div>
</section>

      <section class="card" v-if="isAdmin && activePanel === 'devices'">
        <h2>设备建档</h2>
        <form class="form" @submit.prevent="createDevice">
          <label>
            设备名称
            <input v-model="deviceForm.name" placeholder="呼吸机" />
          </label>
          <label>
            产品型号
            <input v-model="deviceForm.model" placeholder="型号" />
          </label>
          <label>
            设备SN
            <input v-model="deviceForm.sn" placeholder="唯一序列号" />
          </label>
          <button type="submit">创建设备</button>
          <p v-if="deviceError" class="error">{{ deviceError }}</p>
        </form>
        <label>
          搜索设备
          <input v-model="deviceSearch" placeholder="SN/型号" />
        </label>

      
        <div class="table">
          <div class="row head">
            <span>ID</span>
            <span>名称</span>
            <span>型号</span>
            <span>SN</span>
          </div>
          <div v-for="item in filteredDevices()" :key="item.id" class="row">
            <span>{{ item.id }}</span>
            <span>{{ item.name }}</span>
            <span>{{ item.model }}</span>
            <span>{{ item.sn }}</span>
          </div>
        </div>
</section>

      <section class="card" v-if="activePanel === 'create-work-order'">
        <h2>快速建单</h2>
        <form class="form" @submit.prevent="createWorkOrder">
          <label>
            报修来源
            <select v-model="form.source">
              <option value="terminal">终端</option>
              <option value="agent">代理商</option>
            </select>
          </label>
          <label>
            报修渠道
            <input v-model="form.report_channel" placeholder="电话/微信/邮件" />
          </label>
          <label>
            联系人姓名
            <input v-model="form.contact_name" placeholder="联系人" />
          </label>
          <label>
            联系电话
            <input v-model="form.contact_phone" placeholder="手机号" />
          </label>
          <label>
            联系邮箱
            <input v-model="form.contact_email" placeholder="邮箱" />
          </label>
          <label>
            产品名称
            <input v-model="form.product_name" placeholder="产品名称" />
          </label>
          <label>
            产品型号
            <input v-model="form.product_model" placeholder="产品型号" />
          </label>
          <label>
            设备SN
            <input v-model="form.device_sn" placeholder="设备SN" />
          </label>
          
          <label>
            关联客户ID（可选）
            <input v-model="form.customer" placeholder="客户ID" />
          </label>
          <label>
            关联代理商ID（可选）
            <input v-model="form.agent" placeholder="代理商ID" />
          </label>
<label>
            设备ID（可选）
            <input v-model="form.device" placeholder="设备ID" />
          </label>
          <label>
            出库日期
            <input v-model="form.ship_date" type="date" />
          </label>
          <label>
            首次使用日期
            <input v-model="form.first_use_date" type="date" />
          </label>
          <label>
            问题发生日期
            <input v-model="form.issue_date" type="date" />
          </label>
          <label>
            报修日期
            <input v-model="form.report_date" type="date" />
          </label>
          <label>
            问题描述
            <textarea
              v-model="form.description"
              placeholder="客户原话 / 报警代码"
              rows="3"
            ></textarea>
          </label>
          <label>
            报警/错误代码
            <input v-model="form.error_code" placeholder="错误代码" />
          </label>
          <label>
            是否影响治疗
            <select v-model="form.affects_therapy">
              <option :value="true">是</option>
              <option :value="false">否</option>
            </select>
          </label>
          <label>
            是否仍在使用
            <select v-model="form.still_in_use">
              <option :value="true">是</option>
              <option :value="false">否</option>
            </select>
          </label>
          <label>
            发生时是否连接患者
            <select v-model="form.connected_to_patient">
              <option :value="true">是</option>
              <option :value="false">否</option>
            </select>
          </label>
          <label>
            是否造成人身伤害
            <select v-model="form.injury_flag">
              <option :value="true">是</option>
              <option :value="false">否</option>
            </select>
          </label>
          <label>
            代理商初判
            <select v-model="form.initial_judgement">
              <option value="使用">使用</option>
              <option value="设备">设备</option>
              <option value="不确定">不确定</option>
            </select>
          </label>
          <label>
            是否建议升级新奈
            <select v-model="form.suggest_escalation">
              <option :value="true">是</option>
              <option :value="false">否</option>
            </select>
          </label>
          <button type="submit">提交工单</button>
          <p v-if="error" class="error">{{ error }}</p>
        </form>
      </section>

      <section class="card" v-if="isInternal && activePanel === 'work-order-board'">
        <h2>工单看板</h2>
        <div class="toolbar">
          <button type="button" @click="loadWorkOrderBoard">刷新看板</button>
          <select v-model="batchStatus">
            <option value="">批量状态(可选)</option>
            <option value="triage">初判</option>
            <option value="warranty">保修判定</option>
            <option value="repair">维修处理中</option>
            <option value="closed">已关闭</option>
          </select>
          <input v-model="batchHandler" placeholder="批量处理人(可选)" />
          <button type="button" @click="applyBoardBatchUpdate">批量应用</button>
        </div>
        <p class="muted">总数 {{ boardSummary.total }}，新建 {{ boardSummary.new }}，处理中 {{ boardSummary.repair }}</p>
        <div class="kanban">
          <div
            v-for="column in boardColumns"
            :key="column.key"
            class="kanban-col"
            @dragover.prevent
            @drop="onBoardDrop(column.key)"
          >
            <h4>{{ column.label }} ({{ column.items.length }})</h4>
            <button
              v-for="item in column.items"
              :key="`board-${item.id}`"
              type="button"
              class="kanban-card"
              draggable="true"
              :class="{ selected: selectedBoardIds.includes(item.id) }"
              @dragstart="onBoardDragStart(item.id)"
              @click="toggleBoardSelection(item.id)"
            >
              <span>{{ item.work_order_no }}</span>
              <span>{{ item.contact_name || "-" }}</span>
              <span>{{ item.handler || "未分配" }}</span>
              <span :class="item.sla_overdue ? 'error' : ''">{{ item.sla_remaining_hours }}h</span>
            </button>
          </div>
        </div>
      </section>

      <section class="card" v-if="isInternal && activePanel === 'rules-center'">
        <h2>规则中心</h2>
        <button type="button" @click="loadDispatchRules">刷新规则</button>
        <div class="table">
          <div class="row head">
            <span>ID</span>
            <span>区域</span>
            <span>处理人</span>
            <span>负载</span>
          </div>
          <div v-for="item in dispatchRules" :key="`rule-${item.id}`" class="row">
            <span>{{ item.id }}</span>
            <span>{{ item.region }}</span>
            <span>{{ item.handler_name }}</span>
            <span>{{ item.current_load }}</span>
          </div>
        </div>
      </section>

      <section class="card" v-if="isInternal && activePanel === 'status'">
        <h2>工单流转</h2>
        <form class="form" @submit.prevent="updateWorkOrderStatus">
          <label>
            工单号
            <input v-model="statusForm.work_order_no" placeholder="工单号" />
          </label>
          <label>
            目标状态
            <select v-model="statusForm.status">
              <option value="triage">初判</option>
              <option value="warranty">保修判定</option>
              <option value="repair">维修处理中</option>
              <option value="closed">已关闭</option>
            </select>
          </label>
          <button type="submit">更新状态</button>
          <p v-if="statusError" class="error">{{ statusError }}</p>
        </form>
      </section>

      <section class="card" v-if="isInternal && activePanel === 'warranty'">
        <h2>保修判定</h2>
        <form class="form" @submit.prevent="createWarrantyDecision">
          <label>
            工单号
            <input v-model="warrantyForm.work_order_no" placeholder="工单号" />
          </label>
          <label>
            出库日期
            <input v-model="warrantyForm.ship_date" type="date" />
          </label>
          <label>
            保修期（月）
            <input v-model="warrantyForm.warranty_months" type="number" />
          </label>
          <label>
            判定结果
            <select v-model="warrantyForm.result">
              <option value="保内">保内</option>
              <option value="过保">过保</option>
            </select>
          </label>
          <label>
            判定依据
            <input v-model="warrantyForm.basis" placeholder="依据说明" />
          </label>
          <label>
            判定日期
            <input v-model="warrantyForm.decision_date" type="date" />
          </label>
          <label>
            判定人
            <input v-model="warrantyForm.decided_by" placeholder="判定人" />
          </label>
          <button type="submit">提交判定</button>
          <p v-if="warrantyError" class="error">{{ warrantyError }}</p>
        </form>
      </section>

      <section class="card" v-if="isInternal && activePanel === 'repair'">
        <h2>维修服务单</h2>
        <form class="form" @submit.prevent="createRepairReport">
          <label>
            工单号
            <input v-model="repairForm.work_order_no" placeholder="工单号" />
          </label>
          <label>
            维修类型
            <select v-model="repairForm.repair_type">
              <option value="remote">远程</option>
              <option value="onsite">现场</option>
              <option value="return">返修</option>
            </select>
          </label>
          <label>
            故障确认
            <select v-model="repairForm.fault_confirmed">
              <option :value="true">是</option>
              <option :value="false">否</option>
            </select>
          </label>
          <label>
            故障原因分析
            <input v-model="repairForm.root_cause" placeholder="原因分析" />
          </label>
          <label>
            维修措施
            <input v-model="repairForm.action" placeholder="说明" />
          </label>
          <label>
            是否更换配件
            <select v-model="repairForm.part_replaced">
              <option :value="true">是</option>
              <option :value="false">否</option>
            </select>
          </label>
          <label>
            更换配件名称
            <input v-model="repairForm.part_name" placeholder="配件名称" />
          </label>
          <label>
            更换配件编号
            <input v-model="repairForm.part_no" placeholder="配件编号" />
          </label>
          <label>
            更换配件SN
            <input v-model="repairForm.part_sn" placeholder="配件SN" />
          </label>
          <label>
            维修后功能测试方式
            <input v-model="repairForm.test_method" placeholder="测试方式" />
          </label>
          <label>
            测试结果
            <input v-model="repairForm.test_result" placeholder="结果" />
          </label>
          <label>
            维修完成日期
            <input v-model="repairForm.finished_at" type="date" />
          </label>
          <label>
            维修工程师
            <input v-model="repairForm.engineer" placeholder="工程师" />
          </label>
          <label>
            客户/代理商确认人
            <input v-model="repairForm.confirm_by" placeholder="确认人" />
          </label>
          <label>
            确认日期
            <input v-model="repairForm.confirm_date" type="date" />
          </label>
          <button type="submit">提交维修单</button>
          <p v-if="repairError" class="error">{{ repairError }}</p>
        </form>
      </section>

      <section class="card" v-if="isInternal && activePanel === 'parts'">
        <h2>配件申请</h2>
        <form class="form" @submit.prevent="createPartRequest">
          <label>
            工单号
            <input v-model="partForm.work_order_no" placeholder="工单号" />
          </label>
          <label>
            设备SN
            <input v-model="partForm.device_sn" placeholder="设备SN" />
          </label>
          <label>
            配件名称
            <input v-model="partForm.part_name" placeholder="配件名称" />
          </label>
          <label>
            配件编号
            <input v-model="partForm.part_no" placeholder="配件编号" />
          </label>
          <label>
            故障描述
            <input v-model="partForm.fault_desc" placeholder="故障描述" />
          </label>
          <label>
            更换原因
            <input v-model="partForm.change_reason" placeholder="原因" />
          </label>
          <label>
            是否保内
            <select v-model="partForm.warranty_flag">
              <option :value="true">是</option>
              <option :value="false">否</option>
            </select>
          </label>
          <label>
            审批结论
            <input v-model="partForm.decision" placeholder="审批结论" />
          </label>
          <label>
            审批人
            <input v-model="partForm.decided_by" placeholder="审批人" />
          </label>
          <label>
            审批日期
            <input v-model="partForm.decision_date" type="date" />
          </label>
          <label>
            备注
            <input v-model="partForm.remark" placeholder="备注" />
          </label>
          <button type="submit">提交申请</button>
          <p v-if="partError" class="error">{{ partError }}</p>
        </form>
      </section>

      <section class="card" v-if="isInternal && activePanel === 'part-returns'">
        <h2>旧件返还登记</h2>
        <form class="form" @submit.prevent="createPartReturn">
          <label>
            工单号
            <input v-model="returnForm.work_order_no" placeholder="工单号" />
          </label>
          <label>
            旧件名称
            <input v-model="returnForm.part_name" placeholder="旧件名称" />
          </label>
          <label>
            旧件SN
            <input v-model="returnForm.part_sn" placeholder="旧件SN" />
          </label>
          <label>
            返还日期
            <input v-model="returnForm.return_date" type="date" />
          </label>
          <label>
            返还方式
            <input v-model="returnForm.return_method" placeholder="返还方式" />
          </label>
          <label>
            验收结果
            <input v-model="returnForm.inspection_result" placeholder="验收结果" />
          </label>
          <label>
            验收人
            <input v-model="returnForm.inspector" placeholder="验收人" />
          </label>
          <label>
            备注
            <input v-model="returnForm.remark" placeholder="备注" />
          </label>
          <button type="submit">提交返还</button>
          <p v-if="returnError" class="error">{{ returnError }}</p>
        </form>
      </section>

      <section class="card" v-if="isInternal && activePanel === 'close'">
        <h2>关闭确认</h2>
        <form class="form" @submit.prevent="closeWorkOrder">
          <label>
            工单号
            <input v-model="closeForm.work_order_no" placeholder="工单号" />
          </label>
          <label>
            关闭方式
            <input v-model="closeForm.close_method" placeholder="关闭方式" />
          </label>
          <label>
            处理结果说明
            <input v-model="closeForm.result" placeholder="简要说明" />
          </label>
          <button type="submit">确认关闭</button>
          <p v-if="closeError" class="error">{{ closeError }}</p>
        </form>
      </section>

      <section class="card" v-if="isInternal && activePanel === 'complaint'">
        <h2>投诉与升级</h2>
        <form class="form" @submit.prevent="createComplaint">
          <label>
            工单号
            <input v-model="complaintForm.work_order_no" placeholder="工单号" />
          </label>
          <label>
            投诉等级
            <select v-model="complaintForm.level">
              <option value="low">低</option>
              <option value="medium">中</option>
              <option value="high">高</option>
              <option value="critical">紧急</option>
            </select>
          </label>
          <label>
            升级对象
            <input v-model="complaintForm.owner" placeholder="负责人/升级对象" />
          </label>
          <label>
            描述
            <textarea v-model="complaintForm.description" rows="3"></textarea>
          </label>
          <button type="submit">提交投诉</button>
          <p v-if="complaintError" class="error">{{ complaintError }}</p>
        </form>
      </section>

      <section class="card" v-if="isAdmin && activePanel === 'authorization'">
        <h2>授权管理</h2>
        <form class="form" @submit.prevent="createAuthorization">
          <label>
            代理商ID
            <input v-model="authorizationForm.agent" placeholder="代理商ID" />
          </label>
          <label>
            授权类型
            <select v-model="authorizationForm.authorization_type">
              <option value="repair">维修授权</option>
              <option value="parts">配件授权</option>
              <option value="service">服务授权</option>
            </select>
          </label>
          <label>
            状态
            <select v-model="authorizationForm.status">
              <option value="active">有效</option>
              <option value="suspended">暂停</option>
            </select>
          </label>
          <button type="submit">提交授权</button>
          <p v-if="authorizationError" class="error">{{ authorizationError }}</p>
        </form>
      </section>

      <section class="card" v-if="isAdmin && activePanel === 'training'">
        <h2>培训记录</h2>
        <form class="form" @submit.prevent="createTraining">
          <label>
            代理商ID
            <input v-model="trainingForm.agent" placeholder="代理商ID" />
          </label>
          <label>
            课程名称
            <input v-model="trainingForm.course_name" placeholder="课程名称" />
          </label>
          <label>
            分数
            <input v-model="trainingForm.score" type="number" />
          </label>
          <button type="submit">提交培训</button>
          <p v-if="trainingError" class="error">{{ trainingError }}</p>
        </form>
      </section>

      <section class="card" v-if="isInternal && activePanel === 'route-replay'">
        <h2>路由规则回放</h2>
        <form class="form" @submit.prevent="runRouteReplay">
          <label>
            区域
            <input v-model="routeReplayForm.region" placeholder="如：上海" />
          </label>
          <label>
            产品型号
            <input v-model="routeReplayForm.product_model" placeholder="如：ST30" />
          </label>
          <label>
            优先级
            <select v-model="routeReplayForm.priority">
              <option value="low">低</option>
              <option value="medium">中</option>
              <option value="high">高</option>
              <option value="urgent">紧急</option>
            </select>
          </label>
          <label>
            责任主体
            <select v-model="routeReplayForm.responsible_party">
              <option value="xinnai">新奈</option>
              <option value="agent">代理商</option>
              <option value="unknown">未知</option>
            </select>
          </label>
          <button type="submit">开始回放</button>
        </form>
        <p v-if="routeReplayWinner" class="muted">命中处理人: {{ routeReplayWinner.handler_name }} (规则ID {{ routeReplayWinner.id }})</p>
        <div class="table">
          <div class="row head">
            <span>规则ID</span>
            <span>处理人</span>
            <span>角色</span>
            <span>匹配</span>
          </div>
          <div v-for="item in routeReplayCandidates" :key="`route-${item.id}`" class="row">
            <span>{{ item.id }}</span>
            <span>{{ item.handler_name }}</span>
            <span>{{ item.role }}</span>
            <span>{{ item.matched ? "是" : "否" }} / {{ item.score }}</span>
          </div>
        </div>
        <div class="detail-list" v-if="routeReplayCandidates.length">
          <div class="group" v-for="item in routeReplayCandidates.slice(0, 5)" :key="`route-reason-${item.id}`">
            <h4>规则 {{ item.id }} - {{ item.handler_name }}</h4>
            <div class="muted">{{ (item.reasons || []).join("；") }}</div>
          </div>
        </div>
      </section>

      <section class="card" v-if="isInternal && activePanel === 'rma'">
        <h2>返修 / 换机 / DOA</h2>
        <form class="form" @submit.prevent="createRmaRecord">
          <label>
            工单号
            <input v-model="rmaForm.work_order_no" placeholder="工单号" />
          </label>
          <label>
            类型
            <select v-model="rmaForm.rma_type">
              <option value="rma">返修</option>
              <option value="swap">换机</option>
              <option value="doa">DOA</option>
            </select>
          </label>
          <label>
            原因
            <input v-model="rmaForm.reason" placeholder="原因说明" />
          </label>
          <button type="submit">提交记录</button>
          <p v-if="rmaError" class="error">{{ rmaError }}</p>
        </form>
      </section>

      <section class="card" v-if="isInternal && activePanel === 'sla-alerts'">
        <h2>SLA预警</h2>
        <button type="button" @click="loadSlaAlerts">刷新预警</button>
        <p class="muted">
          告警 {{ slaAlertSummary.total_alerts }} | 超时 {{ slaAlertSummary.overdue }} | 高风险 {{ slaAlertSummary.high_risk }}
        </p>
        <div class="table">
          <div class="row head">
            <span>工单号</span>
            <span>状态</span>
            <span>负责人</span>
            <span>剩余(小时)</span>
          </div>
          <div v-for="item in slaAlerts" :key="`sla-${item.id}`" class="row">
            <span>{{ item.work_order_no }}</span>
            <span>{{ statusLabel(item.status) }}</span>
            <span>{{ item.handler || "-" }}</span>
            <span :class="item.sla_overdue ? 'error' : ''">{{ item.sla_remaining_hours }}</span>
          </div>
        </div>
      </section>

      <section class="card" v-if="isAdmin && activePanel === 'sla'">
        <h2>SLA看板</h2>
        <div class="table">
          <div class="row head">
            <span>指标</span>
            <span>数值</span>
            <span>说明</span>
            <span>状态</span>
          </div>
          <div class="row">
            <span>超时工单</span>
            <span>{{ slaStats.overdue }}</span>
            <span>超过48小时未关闭</span>
            <span class="tag warn">关注</span>
          </div>
          <div class="row">
            <span>平均响应</span>
            <span>{{ slaStats.avgResponse }}</span>
            <span>小时</span>
            <span class="tag">正常</span>
          </div>
          <div class="row">
            <span>平均关闭</span>
            <span>{{ slaStats.avgClose }}</span>
            <span>小时</span>
            <span class="tag">正常</span>
          </div>
        </div>
      </section>

      <section class="card" v-if="activePanel === 'self-service'">
        <h2>自助报修入口 V1</h2>
        <p class="muted">用于客户短信验证后提交工单，可先在这里做联调。</p>
        <form class="form" @submit.prevent="sendPublicCode">
          <label>
            手机号
            <input v-model="publicForm.contact_phone" placeholder="用于接收验证码" />
          </label>
          <button type="submit">发送验证码</button>
        </form>
        <form class="form" @submit.prevent="submitPublicReport">
          <label>
            联系人
            <input v-model="publicForm.contact_name" />
          </label>
          <label>
            验证码
            <input v-model="publicForm.sms_code" />
          </label>
          <label>
            问题描述
            <textarea v-model="publicForm.description" rows="3"></textarea>
          </label>
          <label>
            产品型号
            <input v-model="publicForm.product_model" />
          </label>
          <label>
            设备SN（系列号，必填）
            <input v-model="publicForm.device_sn" />
          </label>
          <label>
            附件上传（可多选）
            <input :key="publicFileInputKey" type="file" multiple @change="onPublicFilesChange" />
          </label>
          <button type="submit">提交自助报修</button>
        </form>
        <form class="form" @submit.prevent="queryPublicStatus">
          <label>
            工单号
            <input v-model="publicQuery.work_order_no" />
          </label>
          <label>
            手机号
            <input v-model="publicQuery.contact_phone" />
          </label>
          <button type="submit">查询状态</button>
        </form>
        <p v-if="publicInfo" class="muted">{{ publicInfo }}</p>
        <div v-if="publicStatus" class="group">
          <h4>查询结果</h4>
          <div>工单号: {{ publicStatus.work_order_no }}</div>
          <div>状态: {{ publicStatus.status_label }}</div>
          <div>下一步: {{ publicStatus.next_action }}</div>
          <div>SLA剩余: {{ publicStatus.sla_remaining_hours }} 小时</div>
        </div>
      </section>

      <section class="card" v-if="isAdmin && activePanel === 'quality'">
        <h2>质量统计</h2>
        <div class="table">
          <div class="row head">
            <span>指标</span>
            <span>数值</span>
            <span>说明</span>
            <span>趋势</span>
          </div>
          <div class="row">
            <span>一次解决率</span>
            <span>{{ qualityStats.fcr }}%</span>
            <span>首次处理即关闭</span>
            <span class="tag ok">↑</span>
          </div>
          <div class="row">
            <span>配件更换率</span>
            <span>{{ qualityStats.partRate }}%</span>
            <span>维修中更换配件占比</span>
            <span class="tag">→</span>
          </div>
          <div class="row">
            <span>投诉率</span>
            <span>{{ qualityStats.complaintRate }}%</span>
            <span>投诉工单占比</span>
            <span class="tag warn">↑</span>
          </div>
        </div>
      </section>

      <section class="card" v-if="isAdmin && activePanel === 'audit'">
        <h2>审计日志</h2>
        <div class="table">
          <div class="row head">
            <span>时间</span>
            <span>操作者</span>
            <span>动作</span>
            <span>对象</span>
          </div>
          <div v-for="item in auditLogs" :key="item.id" class="row">
            <span>{{ formatTime(item.created_at) }}</span>
            <span>{{ item.actor }}</span>
            <span>{{ item.action }}</span>
            <span>{{ item.target_type }}</span>
          </div>
        </div>
      </section>

      <section class="card" v-if="activePanel === 'work-orders'">
        <h2>工单列表</h2>
        <label>
          搜索工单
          <input v-model="workOrderSearch" placeholder="工单号/设备SN/联系人" />
        </label>

        <div class="table">
          <div class="row head">
            <span>工单号</span>
            <span>状态</span>
            <span>设备</span>
          </div>
          <div v-for="item in filteredWorkOrders()" :key="item.id" class="row" @click="selectWorkOrder(item)">
            <span>{{ item.work_order_no }}</span>
            <span class="tag" :class="statusClass(item.status)">
              {{ statusLabel(item.status) }}
            </span>
            <span>{{ item.device || "-" }}</span>
          </div>
        </div>
      </section>

      <section class="card" v-if="activePanel === 'work-order-detail'">
        <h2>工单详情</h2>
        <div class="detail" v-if="selectedWorkOrder">
          <div><strong>工单号:</strong> {{ selectedWorkOrder.work_order_no }}</div>
          <div><strong>状态:</strong> {{ statusLabel(selectedWorkOrder.status) }}</div>
          <div><strong>报修来源:</strong> {{ selectedWorkOrder.source }}</div>
          <div><strong>联系人:</strong> {{ selectedWorkOrder.contact_name }}</div>
          <div><strong>联系电话:</strong> {{ selectedWorkOrder.contact_phone }}</div>
          <div><strong>产品型号:</strong> {{ selectedWorkOrder.product_model }}</div>
          <div><strong>设备SN:</strong> {{ selectedWorkOrder.device_sn }}</div>
          <div><strong>问题描述:</strong> {{ selectedWorkOrder.description }}</div>
          <div><strong>错误代码:</strong> {{ selectedWorkOrder.error_code }}</div>
          <div><strong>是否影响治疗:</strong> {{ selectedWorkOrder.affects_therapy ? "是" : "否" }}</div>
          <button type="button" @click="rerouteSelectedWorkOrder">智能重分配</button>
          <p v-if="routeInfo" class="muted">{{ routeInfo }}</p>
        </div>
        <div v-else class="muted">请选择一个工单查看详情</div>
      </section>

      <section class="card" v-if="activePanel === 'context-360'">
        <h2>客户设备360</h2>
        <div v-if="selectedWorkOrder">
          <button type="button" @click="loadContext360">刷新360视图</button>
          <p v-if="contextError" class="error">{{ contextError }}</p>
          <div v-if="context360" class="detail-list">
            <div class="group">
              <h4>客户画像</h4>
              <div>客户: {{ context360.customer?.name || "-" }}</div>
              <div>联系人: {{ context360.customer?.contact_name || "-" }}</div>
              <div>电话: {{ context360.customer?.contact_phone || "-" }}</div>
            </div>
            <div class="group">
              <h4>设备画像</h4>
              <div>设备: {{ context360.device?.name || "-" }}</div>
              <div>型号: {{ context360.device?.model || "-" }}</div>
              <div>SN: {{ context360.device?.sn || "-" }}</div>
            </div>
            <div class="group">
              <h4>客户历史工单</h4>
              <div v-for="item in context360.recent_customer_orders || []" :key="`c-${item.id}`" class="row">
                <span>{{ item.work_order_no }}</span>
                <span>{{ statusLabel(item.status) }}</span>
                <span>{{ formatTime(item.created_at) }}</span>
                <span>-</span>
              </div>
            </div>
            <div class="group">
              <h4>知识库建议</h4>
              <div v-for="item in context360.knowledge || []" :key="`k-${item.id}`" class="row">
                <span>{{ item.title }}</span>
                <span>{{ item.category || "-" }}</span>
                <span>-</span>
                <span>-</span>
              </div>
            </div>
          </div>
          <div v-else class="muted">点击刷新加载客户设备360数据</div>
        </div>
        <div v-else class="muted">请先在左侧选中工单</div>
      </section>

      <section class="card" v-if="activePanel === 'work-order-edit'">
        <h2>工单详情编辑</h2>
        <div v-if="selectedWorkOrder" class="form">
          <label>
            工单号
            <input v-model="detailForm.work_order_no" readonly />
          </label>
          <label>
            状态
            <select v-model="detailForm.status">
              <option value="new">新建</option>
              <option value="triage">初判</option>
              <option value="warranty">保修判定</option>
              <option value="repair">维修处理中</option>
              <option value="closed">已关闭</option>
            </select>
          </label>
          <label>
            报修渠道
            <input v-model="detailForm.report_channel" />
          </label>
          <label>
            联系人姓名
            <input v-model="detailForm.contact_name" />
          </label>
          <label>
            联系电话
            <input v-model="detailForm.contact_phone" />
          </label>
          <label>
            联系邮箱
            <input v-model="detailForm.contact_email" />
          </label>
          <label>
            产品名称
            <input v-model="detailForm.product_name" />
          </label>
          <label>
            产品型号
            <input v-model="detailForm.product_model" />
          </label>
          <label>
            设备SN
            <input v-model="detailForm.device_sn" />
          </label>
          <label>
            出库日期
            <input v-model="detailForm.ship_date" type="date" />
          </label>
          <label>
            首次使用日期
            <input v-model="detailForm.first_use_date" type="date" />
          </label>
          <label>
            问题发生日期
            <input v-model="detailForm.issue_date" type="date" />
          </label>
          <label>
            报修日期
            <input v-model="detailForm.report_date" type="date" />
          </label>
          <label>
            报警/错误代码
            <input v-model="detailForm.error_code" />
          </label>
          <label>
            是否影响治疗
            <select v-model="detailForm.affects_therapy">
              <option :value="true">是</option>
              <option :value="false">否</option>
            </select>
          </label>
          <label>
            是否仍在使用
            <select v-model="detailForm.still_in_use">
              <option :value="true">是</option>
              <option :value="false">否</option>
            </select>
          </label>
          <label>
            发生时是否连接患者
            <select v-model="detailForm.connected_to_patient">
              <option :value="true">是</option>
              <option :value="false">否</option>
            </select>
          </label>
          <label>
            是否造成人身伤害
            <select v-model="detailForm.injury_flag">
              <option :value="true">是</option>
              <option :value="false">否</option>
            </select>
          </label>
          <label>
            代理商初判
            <input v-model="detailForm.initial_judgement" />
          </label>
          <label>
            是否建议升级新奈
            <select v-model="detailForm.suggest_escalation">
              <option :value="true">是</option>
              <option :value="false">否</option>
            </select>
          </label>
          <label>
            责任主体
            <input v-model="detailForm.responsible_party" />
          </label>
          <label>
            关闭方式
            <input v-model="detailForm.close_method" />
          </label>
          <label>
            问题描述
            <textarea v-model="detailForm.description" rows="3"></textarea>
          </label>
          <button type="button" @click="saveWorkOrderDetail">保存</button>
          <p v-if="detailError" class="error">{{ detailError }}</p>
        </div>
        <div v-else class="muted">请选择一个工单编辑</div>
      </section>

      <section class="card" v-if="activePanel === 'work-order-related'">
        <h2>工单关联记录</h2>
        <div v-if="selectedWorkOrder" class="table">
          <div class="row head">
            <span>类型</span>
            <span>数量</span>
            <span>最新记录</span>
            <span>备注</span>
          </div>
          <div class="row">
            <span>保修判定</span>
            <span>{{ relatedByWorkOrder(warrantyDecisions, selectedWorkOrder.id).length }}</span>
            <span>{{ relatedByWorkOrder(warrantyDecisions, selectedWorkOrder.id)[0]?.result || '-' }}</span>
            <span>{{ relatedByWorkOrder(warrantyDecisions, selectedWorkOrder.id)[0]?.basis || '-' }}</span>
          </div>
          <div class="row">
            <span>维修服务单</span>
            <span>{{ relatedByWorkOrder(repairReports, selectedWorkOrder.id).length }}</span>
            <span>{{ relatedByWorkOrder(repairReports, selectedWorkOrder.id)[0]?.repair_type || '-' }}</span>
            <span>{{ relatedByWorkOrder(repairReports, selectedWorkOrder.id)[0]?.action || '-' }}</span>
          </div>
          <div class="row">
            <span>配件申请</span>
            <span>{{ relatedByWorkOrder(partRequests, selectedWorkOrder.id).length }}</span>
            <span>{{ relatedByWorkOrder(partRequests, selectedWorkOrder.id)[0]?.part_name || '-' }}</span>
            <span>{{ relatedByWorkOrder(partRequests, selectedWorkOrder.id)[0]?.decision || '-' }}</span>
          </div>
          <div class="row">
            <span>旧件返还</span>
            <span>{{ relatedByWorkOrder(partReturns, selectedWorkOrder.id).length }}</span>
            <span>{{ relatedByWorkOrder(partReturns, selectedWorkOrder.id)[0]?.part_name || '-' }}</span>
            <span>{{ relatedByWorkOrder(partReturns, selectedWorkOrder.id)[0]?.inspection_result || '-' }}</span>
          </div>
          <div class="row">
            <span>投诉</span>
            <span>{{ relatedByWorkOrder(complaints, selectedWorkOrder.id).length }}</span>
            <span>{{ relatedByWorkOrder(complaints, selectedWorkOrder.id)[0]?.level || '-' }}</span>
            <span>{{ relatedByWorkOrder(complaints, selectedWorkOrder.id)[0]?.status || '-' }}</span>
          </div>
          <div class="row">
            <span>RMA/换机/DOA</span>
            <span>{{ relatedByWorkOrder(rmaRecords, selectedWorkOrder.id).length }}</span>
            <span>{{ relatedByWorkOrder(rmaRecords, selectedWorkOrder.id)[0]?.rma_type || '-' }}</span>
            <span>{{ relatedByWorkOrder(rmaRecords, selectedWorkOrder.id)[0]?.status || '-' }}</span>
          </div>
        </div>
        <div class="detail-list" v-if="selectedWorkOrder">
          <h3>关联记录详情</h3>
          <div class="group">
            <h4>保修判定</h4>
            <div v-for="item in relatedByWorkOrder(warrantyDecisions, selectedWorkOrder.id)" :key="item.id" class="row">
              <span>{{ item.result }}</span>
              <span>{{ item.decision_date || '-' }}</span>
              <span>{{ item.decided_by || '-' }}</span>
              <span>{{ item.basis || '-' }}</span>
            </div>
          </div>
          <div class="group">
            <h4>维修服务单</h4>
            <div v-for="item in relatedByWorkOrder(repairReports, selectedWorkOrder.id)" :key="item.id" class="row">
              <span>{{ item.repair_type }}</span>
              <span>{{ item.finished_at || '-' }}</span>
              <span>{{ item.engineer || '-' }}</span>
              <span>{{ item.action || '-' }}</span>
            </div>
          </div>
          <div class="group">
            <h4>配件申请</h4>
            <div v-for="item in relatedByWorkOrder(partRequests, selectedWorkOrder.id)" :key="item.id" class="row">
              <span>{{ item.part_name }}</span>
              <span>{{ item.part_no || '-' }}</span>
              <span>{{ item.decision || '-' }}</span>
              <span>{{ item.decided_by || '-' }}</span>
            </div>
          </div>
          <div class="group">
            <h4>旧件返还</h4>
            <div v-for="item in relatedByWorkOrder(partReturns, selectedWorkOrder.id)" :key="item.id" class="row">
              <span>{{ item.part_name }}</span>
              <span>{{ item.part_sn || '-' }}</span>
              <span>{{ item.return_date || '-' }}</span>
              <span>{{ item.inspection_result || '-' }}</span>
            </div>
          </div>
          <div class="group">
            <h4>投诉</h4>
            <div v-for="item in relatedByWorkOrder(complaints, selectedWorkOrder.id)" :key="item.id" class="row">
              <span>{{ item.level }}</span>
              <span>{{ item.status }}</span>
              <span>{{ item.owner || '-' }}</span>
              <span>{{ item.description || '-' }}</span>
            </div>
          </div>
          <div class="group">
            <h4>RMA / 换机 / DOA</h4>
            <div v-for="item in relatedByWorkOrder(rmaRecords, selectedWorkOrder.id)" :key="item.id" class="row">
              <span>{{ item.rma_type }}</span>
              <span>{{ item.status }}</span>
              <span>{{ item.shipped_at || '-' }}</span>
              <span>{{ item.reason || '-' }}</span>
            </div>
          </div>
        </div>

        <div v-else class="muted">请选择一个工单查看关联记录</div>
      </section>
      </div>
    </main>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from "vue";
import { lang, setLang, t } from "./i18n";

function resolveApiBase() {
  const injected = window.XINNAI_API_BASE;
  if (injected && String(injected).trim()) {
    return String(injected).trim().replace(/\/$/, "");
  }
  if (window.location.hostname === "127.0.0.1" || window.location.hostname === "localhost") {
    return "http://127.0.0.1:8000/api";
  }
  return `${window.location.protocol}//${window.location.host}/api`;
}

const apiBase = resolveApiBase();
const workOrders = ref([]);
const agents = ref([]);
const customers = ref([]);
const devices = ref([]);
const agentSearch = ref("");
const customerSearch = ref("");
const deviceSearch = ref("");
const error = ref("");
const agentError = ref("");
const customerError = ref("");
const deviceError = ref("");
const statusError = ref("");
const warrantyError = ref("");
const repairError = ref("");
const partError = ref("");
const returnError = ref("");
const closeError = ref("");
const complaintError = ref("");
const authorizationError = ref("");
const trainingError = ref("");
const rmaError = ref("");
const stats = reactive({ today: 0, inProgress: 0, closed: 0 });
const auditLogs = ref([]);
const slaStats = reactive({ overdue: 0, avgResponse: 0, avgClose: 0 });
const qualityStats = reactive({ fcr: 0, partRate: 0, complaintRate: 0 });
const slaAlerts = ref([]);
const slaAlertSummary = reactive({ total_alerts: 0, overdue: 0, high_risk: 0 });
const boardSummary = reactive({ total: 0, new: 0, triage: 0, warranty: 0, repair: 0, closed: 0 });
const boardColumnsRaw = reactive({ new: [], triage: [], warranty: [], repair: [], closed: [] });
const selectedBoardIds = ref([]);
const draggedBoardId = ref(null);
const batchStatus = ref("");
const batchHandler = ref("");
const dispatchRules = ref([]);
const workOrderSearch = ref("");
const workOrderSort = ref("latest");
const workOrderQueue = ref("all");
const activePanel = ref(localStorage.getItem("xinnai_token") ? "work-order-detail" : "self-service");
const selectedWorkOrder = ref(null);
const context360 = ref(null);
const contextError = ref("");
const routeInfo = ref("");
const publicInfo = ref("");
const publicStatus = ref(null);
const publicForm = reactive({
  contact_phone: "",
  contact_name: "",
  sms_code: "",
  description: "",
  product_model: "",
  device_sn: "",
  files: [],
});
const publicFileInputKey = ref(0);
const publicQuery = reactive({
  work_order_no: "",
  contact_phone: "",
});
const routeReplayForm = reactive({
  region: "",
  product_model: "",
  priority: "medium",
  responsible_party: "xinnai",
});
const routeReplayCandidates = ref([]);
const routeReplayWinner = ref(null);
const warrantyDecisions = ref([]);
const repairReports = ref([]);
const partRequests = ref([]);
const partReturns = ref([]);
const complaints = ref([]);
const rmaRecords = ref([]);
const detailForm = reactive({
  id: "",
  work_order_no: "",
  status: "new",
  report_channel: "",
  contact_name: "",
  contact_phone: "",
  contact_email: "",
  product_name: "",
  product_model: "",
  device_sn: "",
  ship_date: "",
  first_use_date: "",
  issue_date: "",
  report_date: "",
  error_code: "",
  affects_therapy: false,
  still_in_use: false,
  connected_to_patient: false,
  injury_flag: false,
  initial_judgement: "",
  suggest_escalation: false,
  responsible_party: "",
  close_method: "",
  description: "",
});
const detailError = ref("");
const importFiles = reactive({ agents: null, customers: null, devices: null, 'work-orders': null });
const importMessage = ref("");
const importErrors = ref([]);
const authForm = reactive({ username: '', password: '' });
const authError = ref('');
const authInfo = ref('');
const token = ref(localStorage.getItem('xinnai_token') || '');
const role = ref(localStorage.getItem('xinnai_role') || '');
const agentScope = ref(localStorage.getItem('xinnai_agent_id') || '');
const isAdmin = computed(() => ['xinnai', 'admin'].includes(role.value));
const isInternal = computed(() => ['xinnai', 'admin', 'engineer', 'cs'].includes(role.value));
const workOrderPanelKeys = ["work-order-board", "work-orders", "work-order-detail", "context-360", "work-order-edit", "work-order-related"];
const groupCollapsed = reactive({
  workorder: false,
  service: false,
  master: false,
  monitor: true,
});
const showWorkOrderSidebar = computed(() => workOrderPanelKeys.includes(activePanel.value));
const panelGroups = computed(() => {
  const groups = [
    {
      key: "workorder",
      label: "工单中心",
      items: [
        { key: "create-work-order", label: "快速建单", visible: true },
        { key: "work-order-board", label: "工单看板", visible: isInternal.value },
        { key: "work-orders", label: "工单列表", visible: true },
        { key: "work-order-detail", label: "工单详情", visible: true },
        { key: "context-360", label: "客户设备360", visible: true },
        { key: "work-order-edit", label: "详情编辑", visible: true },
        { key: "work-order-related", label: "关联记录", visible: true },
      ],
    },
    {
      key: "service",
      label: "服务执行",
      items: [
        { key: "status", label: "工单流转", visible: isInternal.value },
        { key: "warranty", label: "保修判定", visible: isInternal.value },
        { key: "repair", label: "维修服务单", visible: isInternal.value },
        { key: "parts", label: "配件申请", visible: isInternal.value },
        { key: "part-returns", label: "旧件返还", visible: isInternal.value },
        { key: "close", label: "关闭确认", visible: isInternal.value },
        { key: "complaint", label: "投诉升级", visible: isInternal.value },
        { key: "rma", label: "返修/换机/DOA", visible: isInternal.value },
      ],
    },
    {
      key: "master",
      label: "主数据管理",
      items: [
        { key: "import", label: "导入导出", visible: isAdmin.value },
        { key: "rules-center", label: "规则中心", visible: isInternal.value },
        { key: "agents", label: "代理商建档", visible: isAdmin.value },
        { key: "customers", label: "客户建档", visible: isAdmin.value },
        { key: "devices", label: "设备建档", visible: isAdmin.value },
        { key: "authorization", label: "授权管理", visible: isAdmin.value },
        { key: "training", label: "培训记录", visible: isAdmin.value },
        { key: "route-replay", label: "路由规则回放", visible: isInternal.value },
      ],
    },
    {
      key: "monitor",
      label: "运营看板",
      items: [
        { key: "sla-alerts", label: "SLA预警", visible: isInternal.value },
        { key: "sla", label: "SLA看板", visible: isAdmin.value },
        { key: "quality", label: "质量统计", visible: isAdmin.value },
        { key: "audit", label: "审计日志", visible: isAdmin.value },
        { key: "self-service", label: "自助报修入口", visible: true },
        { key: "login", label: "登录", visible: true },
      ],
    },
  ];
  return groups
    .map((group) => ({ ...group, items: group.items.filter((item) => item.visible) }))
    .filter((group) => group.items.length > 0);
});

const form = reactive({
  source: "terminal",
  device: "",
  customer: "",
  agent: "",
  description: "",
  report_channel: "",
  contact_name: "",
  contact_phone: "",
  contact_email: "",
  product_name: "",
  product_model: "",
  device_sn: "",
  ship_date: "",
  first_use_date: "",
  issue_date: "",
  report_date: "",
  error_code: "",
  affects_therapy: false,
  still_in_use: false,
  connected_to_patient: false,
  injury_flag: false,
  initial_judgement: "",
  suggest_escalation: false,
});

const agentForm = reactive({
  name: "",
  status: "active",
  country: "China",
  region: "",
});

const customerForm = reactive({
  name: "",
  customer_type: "terminal",
  contact_name: "",
  contact_phone: "",
  contact_email: "",
  country: "China",
  region: "",
  agent: "",
});

const deviceForm = reactive({
  name: "",
  model: "",
  sn: "",
});

const statusForm = reactive({
  work_order_no: "",
  status: "triage",
});

const warrantyForm = reactive({
  work_order_no: "",
  ship_date: "",
  warranty_months: 12,
  result: "保内",
  basis: "",
  decision_date: "",
  decided_by: "",
});

const repairForm = reactive({
  work_order_no: "",
  repair_type: "remote",
  fault_confirmed: false,
  root_cause: "",
  action: "",
  part_replaced: false,
  part_name: "",
  part_no: "",
  part_sn: "",
  test_method: "",
  test_result: "",
  finished_at: "",
  engineer: "",
  confirm_by: "",
  confirm_date: "",
});

const partForm = reactive({
  work_order_no: "",
  device_sn: "",
  part_name: "",
  part_no: "",
  fault_desc: "",
  change_reason: "",
  warranty_flag: true,
  decision: "",
  decided_by: "",
  decision_date: "",
  remark: "",
});

const returnForm = reactive({
  work_order_no: "",
  part_name: "",
  part_sn: "",
  return_date: "",
  return_method: "",
  inspection_result: "",
  inspector: "",
  remark: "",
});

const closeForm = reactive({
  work_order_no: "",
  close_method: "",
  result: "",
});

const complaintForm = reactive({
  work_order_no: "",
  level: "low",
  owner: "",
  description: "",
});

const authorizationForm = reactive({
  agent: "",
  authorization_type: "repair",
  status: "active",
});

const trainingForm = reactive({
  agent: "",
  course_name: "",
  score: 0,
});

const rmaForm = reactive({
  work_order_no: "",
  rma_type: "rma",
  reason: "",
});

const statusMap = {
  new: "新建",
  triage: "初判",
  warranty: "保修判定",
  repair: "维修处理中",
  closed: "已关闭",
};


function filteredAgents() {
  const term = agentSearch.value.trim().toLowerCase();
  if (!term) return agents.value;
  return agents.value.filter((item) =>
    `${item.name} ${item.region}`.toLowerCase().includes(term)
  );
}

function filteredCustomers() {
  const term = customerSearch.value.trim().toLowerCase();
  if (!term) return customers.value;
  return customers.value.filter((item) =>
    `${item.name} ${item.contact_name || ""}`.toLowerCase().includes(term)
  );
}

function filteredDevices() {
  const term = deviceSearch.value.trim().toLowerCase();
  if (!term) return devices.value;
  return devices.value.filter((item) =>
    `${item.sn} ${item.model}`.toLowerCase().includes(term)
  );
}



function relatedByWorkOrder(list, workOrderId) {
  if (!workOrderId) return [];
  return list.filter((item) => String(item.work_order) === String(workOrderId));
}

function filteredWorkOrders() {
  const term = workOrderSearch.value.trim().toLowerCase();
  return workOrders.value.filter((item) => {
    const textMatch = `${item.work_order_no} ${item.device_sn || ""} ${item.contact_name || ""}`.toLowerCase().includes(term);
    if (!textMatch) return false;
    if (workOrderQueue.value === "all") return true;
    if (workOrderQueue.value === "unassigned") return !item.handler;
    if (workOrderQueue.value === "processing") return item.status !== "closed";
    if (workOrderQueue.value === "closed") return item.status === "closed";
    if (workOrderQueue.value === "overdue") {
      if (item.status === "closed" || !item.created_at) return false;
      return Date.now() - new Date(item.created_at).getTime() > 48 * 60 * 60 * 1000;
    }
    return true;
  });
}

const queueStats = computed(() => {
  const all = workOrders.value.length;
  const unassigned = workOrders.value.filter((item) => !item.handler).length;
  const processing = workOrders.value.filter((item) => item.status !== "closed").length;
  const closed = workOrders.value.filter((item) => item.status === "closed").length;
  const overdue = workOrders.value.filter((item) => {
    if (item.status === "closed" || !item.created_at) return false;
    return Date.now() - new Date(item.created_at).getTime() > 48 * 60 * 60 * 1000;
  }).length;
  return { all, unassigned, processing, overdue, closed };
});

const sortedWorkOrders = computed(() => {
  const list = [...filteredWorkOrders()];
  if (workOrderSort.value === "oldest") {
    return list.sort((a, b) => (a.id || 0) - (b.id || 0));
  }
  if (workOrderSort.value === "status") {
    const rank = { new: 0, triage: 1, warranty: 2, repair: 3, closed: 4 };
    return list.sort((a, b) => {
      const statusGap = (rank[a.status] ?? 99) - (rank[b.status] ?? 99);
      if (statusGap !== 0) return statusGap;
      return (b.id || 0) - (a.id || 0);
    });
  }
  return list.sort((a, b) => (b.id || 0) - (a.id || 0));
});

const boardColumns = computed(() => [
  { key: "new", label: "新建", items: boardColumnsRaw.new || [] },
  { key: "triage", label: "初判", items: boardColumnsRaw.triage || [] },
  { key: "warranty", label: "保修", items: boardColumnsRaw.warranty || [] },
  { key: "repair", label: "维修", items: boardColumnsRaw.repair || [] },
  { key: "closed", label: "关闭", items: boardColumnsRaw.closed || [] },
]);

function openPanel(panelKey) {
  activePanel.value = panelKey;
  if (workOrderPanelKeys.includes(panelKey) && !selectedWorkOrder.value && sortedWorkOrders.value.length) {
    selectWorkOrder(sortedWorkOrders.value[0]);
  }
  if (panelKey === "sla-alerts") {
    loadSlaAlerts();
  }
  if (panelKey === "work-order-board") {
    loadWorkOrderBoard();
  }
  if (panelKey === "rules-center") {
    loadDispatchRules();
  }
  if (panelKey === "context-360" && selectedWorkOrder.value) {
    loadContext360();
  }
}

function toggleGroup(groupKey) {
  groupCollapsed[groupKey] = !groupCollapsed[groupKey];
}

function isGroupCollapsed(groupKey) {
  return !!groupCollapsed[groupKey];
}

function selectWorkOrder(item) {
  selectedWorkOrder.value = item;
  statusForm.work_order_no = item.work_order_no || "";
  statusForm.status = item.status || "triage";
  detailForm.id = item.id;
  detailForm.work_order_no = item.work_order_no || "";
  detailForm.status = item.status || "new";
  detailForm.report_channel = item.report_channel || "";
  detailForm.contact_name = item.contact_name || "";
  detailForm.contact_phone = item.contact_phone || "";
  detailForm.contact_email = item.contact_email || "";
  detailForm.product_name = item.product_name || "";
  detailForm.product_model = item.product_model || "";
  detailForm.device_sn = item.device_sn || "";
  detailForm.ship_date = item.ship_date || "";
  detailForm.first_use_date = item.first_use_date || "";
  detailForm.issue_date = item.issue_date || "";
  detailForm.report_date = item.report_date || "";
  detailForm.error_code = item.error_code || "";
  detailForm.affects_therapy = !!item.affects_therapy;
  detailForm.still_in_use = !!item.still_in_use;
  detailForm.connected_to_patient = !!item.connected_to_patient;
  detailForm.injury_flag = !!item.injury_flag;
  detailForm.initial_judgement = item.initial_judgement || "";
  detailForm.suggest_escalation = !!item.suggest_escalation;
  detailForm.responsible_party = item.responsible_party || "";
  detailForm.close_method = item.close_method || "";
  detailForm.description = item.description || "";
}

function findWorkOrderByNo(workOrderNo) {
  const target = String(workOrderNo || "").trim().toLowerCase();
  if (!target) return null;
  return workOrders.value.find(
    (item) => String(item.work_order_no || "").trim().toLowerCase() === target
  ) || null;
}

async function resolveWorkOrderIdByNo(workOrderNo) {
  let matched = findWorkOrderByNo(workOrderNo);
  if (!matched) {
    await loadWorkOrders();
    matched = findWorkOrderByNo(workOrderNo);
  }
  return matched?.id || null;
}

function statusLabel(status) {
  return statusMap[status] || status;
}

function statusClass(status) {
  if (status === "closed") return "ok";
  if (status === "warranty") return "warn";
  return "";
}

async function loadWorkOrders() {
  const res = await fetch(`${apiBase}/work-orders/`, { headers: authHeaders() });
  const data = await res.json();
  workOrders.value = data;
}

async function loadAgents() {
  const res = await fetch(`${apiBase}/agents/`, { headers: authHeaders() });
  agents.value = await res.json();
}

async function loadCustomers() {
  const res = await fetch(`${apiBase}/customers/`, { headers: authHeaders() });
  customers.value = await res.json();
}

async function loadDevices() {
  const res = await fetch(`${apiBase}/devices/`, { headers: authHeaders() });
  devices.value = await res.json();
}


async function loadWarrantyDecisions() {
  const res = await fetch(`${apiBase}/warranty-decisions/`, { headers: authHeaders() });
  warrantyDecisions.value = await res.json();
}

async function loadRepairReports() {
  const res = await fetch(`${apiBase}/repair-reports/`, { headers: authHeaders() });
  repairReports.value = await res.json();
}

async function loadPartRequests() {
  const res = await fetch(`${apiBase}/part-requests/`, { headers: authHeaders() });
  partRequests.value = await res.json();
}

async function loadPartReturns() {
  const res = await fetch(`${apiBase}/part-returns/`, { headers: authHeaders() });
  partReturns.value = await res.json();
}

async function loadComplaints() {
  const res = await fetch(`${apiBase}/complaints/`, { headers: authHeaders() });
  complaints.value = await res.json();
}

async function loadRmaRecords() {
  const res = await fetch(`${apiBase}/rma-records/`, { headers: authHeaders() });
  rmaRecords.value = await res.json();
}

async function loadDashboard() {
  const res = await fetch(`${apiBase}/dashboard/`, { headers: authHeaders() });
  const data = await res.json();
  stats.today = data.today_new;
  stats.inProgress = data.in_progress;
  stats.closed = data.closed;
  slaStats.overdue = data.overdue;
  slaStats.avgResponse = data.avg_response_hours;
  slaStats.avgClose = data.avg_close_hours;
  qualityStats.fcr = data.fcr_rate;
  qualityStats.partRate = data.part_rate;
  qualityStats.complaintRate = data.complaint_rate;
}

async function loadAuditLogs() {
  const res = await fetch(`${apiBase}/audit-logs/`, { headers: authHeaders() });
  const data = await res.json();
  auditLogs.value = data.slice(-20).reverse();
}

async function loadSlaAlerts() {
  const res = await fetch(`${apiBase}/work-orders/sla_alerts/`, {
    headers: {
      ...authHeaders()
    },
  });
  if (!res.ok) {
    return;
  }
  const data = await res.json();
  slaAlerts.value = data.items || [];
  slaAlertSummary.total_alerts = data.summary?.total_alerts || 0;
  slaAlertSummary.overdue = data.summary?.overdue || 0;
  slaAlertSummary.high_risk = data.summary?.high_risk || 0;
}

async function loadWorkOrderBoard() {
  const res = await fetch(`${apiBase}/work-orders/board/`, {
    headers: {
      ...authHeaders()
    },
  });
  if (!res.ok) return;
  const data = await res.json();
  boardSummary.total = data.summary?.total || 0;
  boardSummary.new = data.summary?.new || 0;
  boardSummary.triage = data.summary?.triage || 0;
  boardSummary.warranty = data.summary?.warranty || 0;
  boardSummary.repair = data.summary?.repair || 0;
  boardSummary.closed = data.summary?.closed || 0;
  boardColumnsRaw.new = data.columns?.new || [];
  boardColumnsRaw.triage = data.columns?.triage || [];
  boardColumnsRaw.warranty = data.columns?.warranty || [];
  boardColumnsRaw.repair = data.columns?.repair || [];
  boardColumnsRaw.closed = data.columns?.closed || [];
  selectedBoardIds.value = [];
}

function toggleBoardSelection(id) {
  if (selectedBoardIds.value.includes(id)) {
    selectedBoardIds.value = selectedBoardIds.value.filter((x) => x !== id);
  } else {
    selectedBoardIds.value = [...selectedBoardIds.value, id];
  }
}

async function applyBoardBatchUpdate() {
  if (!selectedBoardIds.value.length) return;
  const res = await fetch(`${apiBase}/work-orders/batch_update/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders()
    },
    body: JSON.stringify({
      ids: selectedBoardIds.value,
      status: batchStatus.value || null,
      handler: batchHandler.value || null,
    }),
  });
  if (!res.ok) return;
  await loadWorkOrderBoard();
  await loadWorkOrders();
}

function onBoardDragStart(id) {
  draggedBoardId.value = id;
}

async function onBoardDrop(targetStatus) {
  if (!draggedBoardId.value) return;
  const id = draggedBoardId.value;
  draggedBoardId.value = null;
  const res = await fetch(`${apiBase}/work-orders/${id}/`, {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders()
    },
    body: JSON.stringify({ status: targetStatus }),
  });
  if (!res.ok) return;
  await loadWorkOrderBoard();
  await loadWorkOrders();
}

async function loadDispatchRules() {
  const res = await fetch(`${apiBase}/dispatch-rules/`, {
    headers: {
      ...authHeaders()
    },
  });
  if (!res.ok) return;
  dispatchRules.value = await res.json();
}

async function runRouteReplay() {
  routeReplayCandidates.value = [];
  routeReplayWinner.value = null;
  const res = await fetch(`${apiBase}/work-orders/route_replay/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders()
    },
    body: JSON.stringify(routeReplayForm),
  });
  if (!res.ok) return;
  const data = await res.json();
  routeReplayCandidates.value = data.candidates || [];
  routeReplayWinner.value = data.winner;
}

async function loadContext360() {
  contextError.value = "";
  context360.value = null;
  if (!selectedWorkOrder.value?.id) return;
  const res = await fetch(`${apiBase}/work-orders/${selectedWorkOrder.value.id}/context_360/`, {
    headers: {
      ...authHeaders()
    },
  });
  if (!res.ok) {
    contextError.value = `加载失败: ${await res.text()}`;
    return;
  }
  context360.value = await res.json();
}

async function rerouteSelectedWorkOrder() {
  routeInfo.value = "";
  if (!selectedWorkOrder.value?.id) return;
  const res = await fetch(`${apiBase}/work-orders/${selectedWorkOrder.value.id}/reroute/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders()
    },
    body: JSON.stringify({}),
  });
  const raw = await res.text();
  if (!res.ok) {
    routeInfo.value = `重分配失败: ${raw}`;
    return;
  }
  const data = JSON.parse(raw);
  routeInfo.value = `已分配到: ${data.handler || "-"}`;
  await loadWorkOrders();
  const latest = workOrders.value.find((x) => x.id === selectedWorkOrder.value.id);
  if (latest) {
    selectWorkOrder(latest);
  }
}

async function sendPublicCode() {
  publicInfo.value = "";
  const res = await fetch(`${apiBase}/public/send_code/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ contact_phone: publicForm.contact_phone }),
  });
  const raw = await res.text();
  publicInfo.value = res.ok ? "验证码已发送" : `发送失败: ${raw}`;
}

function onPublicFilesChange(event) {
  publicForm.files = Array.from(event.target.files || []);
}

async function submitPublicReport() {
  publicInfo.value = "";
  if (!publicForm.device_sn || !String(publicForm.device_sn).trim()) {
    publicInfo.value = "系列号（设备SN）为必填项";
    return;
  }
  const payload = {
    contact_phone: publicForm.contact_phone,
    contact_name: publicForm.contact_name,
    sms_code: publicForm.sms_code,
    description: publicForm.description,
    product_model: publicForm.product_model,
    device_sn: publicForm.device_sn,
  };
  const res = await fetch(`${apiBase}/public/report/`, {
    method: "POST",
    body: (() => {
      const fd = new FormData();
      Object.keys(payload).forEach((key) => fd.append(key, payload[key] || ""));
      (publicForm.files || []).forEach((file) => fd.append("files", file));
      return fd;
    })(),
  });
  const raw = await res.text();
  if (!res.ok) {
    publicInfo.value = `提交失败: ${raw}`;
    return;
  }
  try {
    const data = JSON.parse(raw);
    publicInfo.value = `提交成功: ${data.work_order_no}`;
    publicQuery.work_order_no = data.work_order_no;
    publicForm.files = [];
    publicFileInputKey.value += 1;
  } catch {
    publicInfo.value = `提交成功: ${raw}`;
  }
  await loadWorkOrders();
}

async function queryPublicStatus() {
  publicInfo.value = "";
  publicStatus.value = null;
  const url = `${apiBase}/public/status/?work_order_no=${encodeURIComponent(publicQuery.work_order_no)}&contact_phone=${encodeURIComponent(publicQuery.contact_phone)}`;
  const res = await fetch(url);
  const raw = await res.text();
  if (!res.ok) {
    publicInfo.value = `查询失败: ${raw}`;
    return;
  }
  publicStatus.value = JSON.parse(raw);
}

function formatTime(value) {
  if (!value) return "-";
  return new Date(value).toLocaleString("zh-CN");
}

async function createDevice() {
  deviceError.value = "";
  if (!deviceForm.name || !deviceForm.model || !deviceForm.sn) {
    deviceError.value = "请填写完整设备信息";
    return;
  }
  const res = await fetch(`${apiBase}/devices/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders()
    },
    body: JSON.stringify(deviceForm),
  });
  if (!res.ok) {
    const detail = await res.text();
    deviceError.value = `创建失败: ${detail}`;
    return;
  }
  deviceForm.name = "";
  deviceForm.model = "";
  deviceForm.sn = "";
  await loadDevices();
}

async function createAgent() {
  agentError.value = "";
  if (!agentForm.name) {
    agentError.value = "请输入代理商名称";
    return;
  }
  const res = await fetch(`${apiBase}/agents/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders()
    },
    body: JSON.stringify(agentForm),
  });
  if (!res.ok) {
    const detail = await res.text();
    agentError.value = `提交失败: ${detail}`;
    return;
  }
  agentForm.name = "";
  agentForm.status = "active";
  agentForm.country = "China";
  agentForm.region = "";
  await loadAgents();
}

async function createCustomer() {
  customerError.value = "";
  if (!customerForm.name) {
    customerError.value = "请输入客户名称";
    return;
  }
  const res = await fetch(`${apiBase}/customers/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders()
    },
    body: JSON.stringify({
      ...customerForm,
      agent: customerForm.agent || null,
    }),
  });
  if (!res.ok) {
    const detail = await res.text();
    customerError.value = `提交失败: ${detail}`;
    return;
  }
  customerForm.name = "";
  customerForm.customer_type = "terminal";
  customerForm.contact_name = "";
  customerForm.contact_phone = "";
  customerForm.contact_email = "";
  customerForm.country = "China";
  customerForm.region = "";
  customerForm.agent = "";
  await loadCustomers();
}

async function createWorkOrder() {
  error.value = "";
  if (!form.description) {
    error.value = "请填写问题描述";
    return;
  }
  const payload = {
    source: form.source,
    description: form.description,
    device: form.device || null,
    customer: form.customer || null,
    agent: form.agent || null,
    report_channel: form.report_channel,
    contact_name: form.contact_name,
    contact_phone: form.contact_phone,
    contact_email: form.contact_email,
    product_name: form.product_name,
    product_model: form.product_model,
    device_sn: form.device_sn,
    ship_date: form.ship_date || null,
    first_use_date: form.first_use_date || null,
    issue_date: form.issue_date || null,
    report_date: form.report_date || null,
    error_code: form.error_code,
    affects_therapy: form.affects_therapy,
    still_in_use: form.still_in_use,
    connected_to_patient: form.connected_to_patient,
    injury_flag: form.injury_flag,
    initial_judgement: form.initial_judgement,
    suggest_escalation: form.suggest_escalation,
  };
  const res = await fetch(`${apiBase}/work-orders/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders()
    },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const detail = await res.text();
    error.value = `提交失败: ${detail}`;
    return;
  }
  form.description = "";
  form.device = "";
  form.customer = "";
  form.agent = "";
  form.report_channel = "";
  form.contact_name = "";
  form.contact_phone = "";
  form.contact_email = "";
  form.product_name = "";
  form.product_model = "";
  form.device_sn = "";
  form.ship_date = "";
  form.first_use_date = "";
  form.issue_date = "";
  form.report_date = "";
  form.error_code = "";
  form.affects_therapy = false;
  form.still_in_use = false;
  form.connected_to_patient = false;
  form.injury_flag = false;
  form.initial_judgement = "";
  form.suggest_escalation = false;
  await loadWorkOrders();
}

async function updateWorkOrderStatus() {
  statusError.value = "";
  if (!statusForm.work_order_no) {
    statusError.value = "请输入工单号";
    return;
  }
  const workOrderId = await resolveWorkOrderIdByNo(statusForm.work_order_no);
  if (!workOrderId) {
    statusError.value = "未找到对应工单号";
    return;
  }
  const res = await fetch(`${apiBase}/work-orders/${workOrderId}/`, {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders()
    },
    body: JSON.stringify({ status: statusForm.status }),
  });
  if (!res.ok) {
    const detail = await res.text();
    statusError.value = `更新失败: ${detail}`;
    return;
  }
  await loadWorkOrders();
}

async function createWarrantyDecision() {
  warrantyError.value = "";
  if (!warrantyForm.work_order_no) {
    warrantyError.value = "请输入工单号";
    return;
  }
  const workOrderId = await resolveWorkOrderIdByNo(warrantyForm.work_order_no);
  if (!workOrderId) {
    warrantyError.value = "未找到对应工单号";
    return;
  }
  const res = await fetch(`${apiBase}/warranty-decisions/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders()
    },
    body: JSON.stringify({
      work_order: workOrderId,
      ship_date: warrantyForm.ship_date || null,
      warranty_months: warrantyForm.warranty_months,
      result: warrantyForm.result,
      basis: warrantyForm.basis,
      decision_date: warrantyForm.decision_date || null,
      decided_by: warrantyForm.decided_by,
    }),
  });
  if (!res.ok) {
    const detail = await res.text();
    warrantyError.value = `提交失败: ${detail}`;
    return;
  }
  warrantyForm.work_order_no = "";
  warrantyForm.basis = "";
  warrantyForm.ship_date = "";
  warrantyForm.warranty_months = 12;
  warrantyForm.decision_date = "";
  warrantyForm.decided_by = "";
}

async function createRepairReport() {
  repairError.value = "";
  if (!repairForm.work_order_no) {
    repairError.value = "请输入工单号";
    return;
  }
  const workOrderId = await resolveWorkOrderIdByNo(repairForm.work_order_no);
  if (!workOrderId) {
    repairError.value = "未找到对应工单号";
    return;
  }
  const res = await fetch(`${apiBase}/repair-reports/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders()
    },
    body: JSON.stringify({
      work_order: workOrderId,
      repair_type: repairForm.repair_type,
      fault_confirmed: repairForm.fault_confirmed,
      root_cause: repairForm.root_cause,
      action: repairForm.action,
      part_replaced: repairForm.part_replaced,
      part_name: repairForm.part_name,
      part_no: repairForm.part_no,
      part_sn: repairForm.part_sn,
      test_method: repairForm.test_method,
      test_result: repairForm.test_result,
      finished_at: repairForm.finished_at || null,
      engineer: repairForm.engineer,
      confirm_by: repairForm.confirm_by,
      confirm_date: repairForm.confirm_date || null,
    }),
  });
  if (!res.ok) {
    const detail = await res.text();
    repairError.value = `提交失败: ${detail}`;
    return;
  }
  repairForm.work_order_no = "";
  repairForm.fault_confirmed = false;
  repairForm.root_cause = "";
  repairForm.action = "";
  repairForm.part_replaced = false;
  repairForm.part_name = "";
  repairForm.part_no = "";
  repairForm.part_sn = "";
  repairForm.test_method = "";
  repairForm.test_result = "";
  repairForm.finished_at = "";
  repairForm.engineer = "";
  repairForm.confirm_by = "";
  repairForm.confirm_date = "";
}

async function createPartRequest() {
  partError.value = "";
  if (!partForm.work_order_no || !partForm.part_name) {
    partError.value = "请输入工单号和配件名称";
    return;
  }
  const workOrderId = await resolveWorkOrderIdByNo(partForm.work_order_no);
  if (!workOrderId) {
    partError.value = "未找到对应工单号";
    return;
  }
  const res = await fetch(`${apiBase}/part-requests/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders()
    },
    body: JSON.stringify({
      work_order: workOrderId,
      device_sn: partForm.device_sn,
      part_name: partForm.part_name,
      part_no: partForm.part_no,
      fault_desc: partForm.fault_desc,
      change_reason: partForm.change_reason,
      warranty_flag: partForm.warranty_flag,
      decision: partForm.decision,
      decided_by: partForm.decided_by,
      decision_date: partForm.decision_date || null,
      remark: partForm.remark,
    }),
  });
  if (!res.ok) {
    const detail = await res.text();
    partError.value = `提交失败: ${detail}`;
    return;
  }
  partForm.work_order_no = "";
  partForm.device_sn = "";
  partForm.part_name = "";
  partForm.part_no = "";
  partForm.fault_desc = "";
  partForm.change_reason = "";
  partForm.warranty_flag = true;
  partForm.decision = "";
  partForm.decided_by = "";
  partForm.decision_date = "";
  partForm.remark = "";
}

async function createPartReturn() {
  returnError.value = "";
  if (!returnForm.work_order_no || !returnForm.part_name) {
    returnError.value = "请输入工单号和旧件名称";
    return;
  }
  const workOrderId = await resolveWorkOrderIdByNo(returnForm.work_order_no);
  if (!workOrderId) {
    returnError.value = "未找到对应工单号";
    return;
  }
  const res = await fetch(`${apiBase}/part-returns/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders()
    },
    body: JSON.stringify({
      work_order: workOrderId,
      part_name: returnForm.part_name,
      part_sn: returnForm.part_sn,
      return_date: returnForm.return_date || null,
      return_method: returnForm.return_method,
      inspection_result: returnForm.inspection_result,
      inspector: returnForm.inspector,
      remark: returnForm.remark,
    }),
  });
  if (!res.ok) {
    const detail = await res.text();
    returnError.value = `提交失败: ${detail}`;
    return;
  }
  returnForm.work_order_no = "";
  returnForm.part_name = "";
  returnForm.part_sn = "";
  returnForm.return_date = "";
  returnForm.return_method = "";
  returnForm.inspection_result = "";
  returnForm.inspector = "";
  returnForm.remark = "";
}

async function closeWorkOrder() {
  closeError.value = "";
  if (!closeForm.work_order_no) {
    closeError.value = "请输入工单号";
    return;
  }
  const workOrderId = await resolveWorkOrderIdByNo(closeForm.work_order_no);
  if (!workOrderId) {
    closeError.value = "未找到对应工单号";
    return;
  }
  const res = await fetch(`${apiBase}/work-orders/${workOrderId}/`, {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders()
    },
    body: JSON.stringify({
      status: "closed",
      close_method: closeForm.close_method,
    }),
  });
  if (!res.ok) {
    const detail = await res.text();
    closeError.value = `关闭失败: ${detail}`;
    return;
  }
  closeForm.work_order_no = "";
  closeForm.close_method = "";
  closeForm.result = "";
  await loadWorkOrders();
}

async function createComplaint() {
  complaintError.value = "";
  if (!complaintForm.work_order_no) {
    complaintError.value = "请输入工单号";
    return;
  }
  const workOrderId = await resolveWorkOrderIdByNo(complaintForm.work_order_no);
  if (!workOrderId) {
    complaintError.value = "未找到对应工单号";
    return;
  }
  const res = await fetch(`${apiBase}/complaints/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders()
    },
    body: JSON.stringify({
      work_order: workOrderId,
      level: complaintForm.level,
      owner: complaintForm.owner,
      description: complaintForm.description,
    }),
  });
  if (!res.ok) {
    const detail = await res.text();
    complaintError.value = `提交失败: ${detail}`;
    return;
  }
  complaintForm.work_order_no = "";
  complaintForm.owner = "";
  complaintForm.description = "";
}

async function createAuthorization() {
  authorizationError.value = "";
  if (!authorizationForm.agent) {
    authorizationError.value = "请输入代理商ID";
    return;
  }
  const res = await fetch(`${apiBase}/authorizations/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders()
    },
    body: JSON.stringify(authorizationForm),
  });
  if (!res.ok) {
    const detail = await res.text();
    authorizationError.value = `提交失败: ${detail}`;
    return;
  }
  authorizationForm.agent = "";
}

async function createTraining() {
  trainingError.value = "";
  if (!trainingForm.agent || !trainingForm.course_name) {
    trainingError.value = "请输入代理商ID和课程名称";
    return;
  }
  const res = await fetch(`${apiBase}/training-records/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders()
    },
    body: JSON.stringify(trainingForm),
  });
  if (!res.ok) {
    const detail = await res.text();
    trainingError.value = `提交失败: ${detail}`;
    return;
  }
  trainingForm.agent = "";
  trainingForm.course_name = "";
  trainingForm.score = 0;
}

async function createRmaRecord() {
  rmaError.value = "";
  if (!rmaForm.work_order_no) {
    rmaError.value = "请输入工单号";
    return;
  }
  const workOrderId = await resolveWorkOrderIdByNo(rmaForm.work_order_no);
  if (!workOrderId) {
    rmaError.value = "未找到对应工单号";
    return;
  }
  const res = await fetch(`${apiBase}/rma-records/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders()
    },
    body: JSON.stringify({
      work_order: workOrderId,
      rma_type: rmaForm.rma_type,
      reason: rmaForm.reason,
    }),
  });
  if (!res.ok) {
    const detail = await res.text();
    rmaError.value = `提交失败: ${detail}`;
    return;
  }
  rmaForm.work_order_no = "";
  rmaForm.reason = "";
}


async function saveWorkOrderDetail() {
  detailError.value = "";
  if (!detailForm.id) {
    detailError.value = "缺少工单号";
    return;
  }
  const res = await fetch(`${apiBase}/work-orders/${detailForm.id}/`, {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders()
    },
    body: JSON.stringify({
      status: detailForm.status,
      report_channel: detailForm.report_channel,
      contact_name: detailForm.contact_name,
      contact_phone: detailForm.contact_phone,
      contact_email: detailForm.contact_email,
      product_name: detailForm.product_name,
      product_model: detailForm.product_model,
      device_sn: detailForm.device_sn,
      ship_date: detailForm.ship_date || null,
      first_use_date: detailForm.first_use_date || null,
      issue_date: detailForm.issue_date || null,
      report_date: detailForm.report_date || null,
      error_code: detailForm.error_code,
      affects_therapy: detailForm.affects_therapy,
      still_in_use: detailForm.still_in_use,
      connected_to_patient: detailForm.connected_to_patient,
      injury_flag: detailForm.injury_flag,
      initial_judgement: detailForm.initial_judgement,
      suggest_escalation: detailForm.suggest_escalation,
      responsible_party: detailForm.responsible_party,
      close_method: detailForm.close_method,
      description: detailForm.description,
    }),
  });
  if (!res.ok) {
    const detail = await res.text();
    detailError.value = `保存失败: ${detail}`;
    return;
  }
  await loadWorkOrders();
}



function authHeaders() {
  const headers = {
    "X-Actor": "frontend",
  };
  if (token.value) {
    headers.Authorization = `Token ${token.value}`;
  }
  if (agentScope.value) {
    headers["X-Agent-Id"] = agentScope.value;
  }
  return headers;
}

async function login() {
  authError.value = "";
  authInfo.value = "";
  if (!authForm.username || !authForm.password) {
    authError.value = "请输入用户名和密码";
    return;
  }
  const res = await fetch(`${apiBase}/auth/login/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(authForm),
  });
  const raw = await res.text();
  if (!res.ok) {
    authError.value = `登录失败: ${raw}`;
    return;
  }
  const data = JSON.parse(raw);
  token.value = data.token;
  role.value = data.role || '';
  agentScope.value = data.agent_id || '';
  localStorage.setItem('xinnai_token', token.value);
  localStorage.setItem('xinnai_role', role.value);
  localStorage.setItem('xinnai_agent_id', agentScope.value);
  authInfo.value = `已登录: ${data.username} (${data.role})`;
}

function logout() {
  token.value = '';
  role.value = '';
  agentScope.value = '';
  localStorage.removeItem('xinnai_token');
  localStorage.removeItem('xinnai_role');
  localStorage.removeItem('xinnai_agent_id');
  authInfo.value = '已退出登录';
}

function onFileChange(event, key) {
  const file = event.target.files[0];
  importFiles[key] = file || null;
}

async function uploadCsv(key) {
  importMessage.value = "";
  const file = importFiles[key];
  if (!file) {
    importMessage.value = "请先选择文件";
    return;
  }
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(`${apiBase}/import/${key}/`, {
    method: "POST",
    headers: {
      ...authHeaders(),
    },
    body: form,
  });
  const raw = await res.text();
  if (!res.ok) {
    importMessage.value = `上传失败: ${raw}`;
    return;
  }
  try {
    const data = JSON.parse(raw);
    const errorCount = data.errors ? data.errors.length : 0;
    importMessage.value = `上传成功: ${data.created} 条，错误 ${errorCount} 条`;
    if (errorCount) {
      importErrors.value = data.errors;
    } else {
      importErrors.value = [];
    }
  } catch (e) {
    importMessage.value = `上传成功: ${raw}`;
  }
  await loadAgents();
  await loadCustomers();
  await loadDevices();
  await loadWorkOrders();
}


function exportImportErrors() {
  if (!importErrors.value.length) return;
  const encoded = encodeURIComponent(JSON.stringify(importErrors.value));
  window.open(`${apiBase}/import/errors-export/?errors=${encoded}`, "_blank");
}

function exportWorkOrders() {
  window.open(`${apiBase}/work-orders-export/`, "_blank");
}

onMounted(loadWorkOrders);
onMounted(loadAuditLogs);
onMounted(loadDashboard);
onMounted(loadAgents);
onMounted(loadCustomers);
onMounted(loadDevices);
onMounted(loadWarrantyDecisions);
onMounted(loadRepairReports);
onMounted(loadPartRequests);
onMounted(loadPartReturns);
onMounted(loadComplaints);
onMounted(loadRmaRecords);
onMounted(loadSlaAlerts);
onMounted(loadWorkOrderBoard);
onMounted(loadDispatchRules);
</script>
