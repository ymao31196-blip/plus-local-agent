const componentErrorMessage = error => error instanceof Error ? error.message : String(error);
// Component Management UI
// Provider discovery, installation, upgrade, and lifecycle management

class ComponentManager {
    constructor(app) {
        this.app = app;
        this.repositories = [];
        this.availableProviders = [];
        this.installedProviders = [];
        this.selectedProvider = null;
        this.marketState = 'unchecked';
        this.marketError = '';
        this.marketRepository = null;
        this.marketNotice = '';
        this.filters = {search:'',category:''};
        this.repositoryError = '';
        this.remoteTasks = new Map();
    }

    async init() {
        try { await this.loadRepositories(); } catch (_) { /* render the repository error inline */ }
        await this.loadInstalledProviders();
    }

    async loadRepositories() {
        try {
            const result = await this.app.invoke('repository_list', {});
            this.repositories = result.repositories || [];
            this.repositoryError = '';
            return this.repositories;
        } catch (error) {
            this.repositoryError = componentErrorMessage(error);
            throw error;
        }
    }

    async addRepository(url, name = '', enabled = true) {
        try {
            const result = await this.app.invoke('repository_add', {
                url: url,
                name: name,
                enabled: enabled
            });
            await this.loadRepositories();
            return result;
        } catch (error) {
            throw new Error(`Failed to add repository: ${componentErrorMessage(error)}`);
        }
    }

    async removeRepository(url) {
        try {
            const result = await this.app.invoke('repository_remove', { url: url });
            await this.loadRepositories();
            return result;
        } catch (error) {
            throw new Error(`Failed to remove repository: ${componentErrorMessage(error)}`);
        }
    }

    async discoverProviders(repositoryUrl = null) {
        try {
            const args = repositoryUrl ? { repository_url: repositoryUrl } : {};
            const result = await this.app.invoke('provider_discover', args);
            this.availableProviders = result.providers || [];
            return result;
        } catch (error) {
            console.error('Failed to discover providers:', error);
            throw error;
        }
    }

    async getProviderDetails(providerId, repositoryUrl) {
        try {
            return await this.app.invoke('provider_details_remote', {
                provider_id: providerId,
                repository_url: repositoryUrl
            });
        } catch (error) {
            throw new Error(`Failed to get provider details: ${componentErrorMessage(error)}`);
        }
    }

    async remotePlan(command, args, verb, host=null, trigger=null) {
        const preview = await this.app.invoke(command, {...args,confirmed:false,expected_sha256:null});
        const label=typeof providerTitle==='function'?providerTitle(args.provider_id):args.provider_id;
        const source=args.repository_url||preview.repository_url||'已登记的组件安装记录';
        const current=preview.current?.version||preview.current_version||preview.from_version||preview.installed_version;
        const next=preview.to_version||preview.version||preview.target_version;
        const version=current&&next?'版本：'+current+' → '+next+'。':next?'目标版本：'+next+'。':'';
        const impact = verb==='卸载'
            ? '移除登记的文件和独立运行环境，未登记的文件保留；正在使用的相关工具可能中断。'
            : verb==='升级'?'会替换这个组件的已登记安装，使用中的组件可能阻止升级。完成后请检查连接。'
            :'安装后仍需单独启用，不会自动扩大授权。';
        let approved;
        if (host) {
            const message=document.createElement('p');message.textContent='来源：'+source+'。'+version+impact;
            const details=document.createElement('details');
            const summary=document.createElement('summary');summary.textContent='查看完整计划';
            const data=document.createElement('pre');data.textContent=JSON.stringify(preview,null,2);details.append(summary,data);
            const accept=document.createElement('button');accept.textContent='确认'+verb;accept.className='primary';
            const cancel=document.createElement('button');cancel.textContent='取消';
            host.replaceChildren(message,details,accept,cancel);
            approved=await new Promise(resolve=>{
                const observer=new MutationObserver(()=>{
                    if(!host.isConnected)finish(false);
                });
                const finish=value=>{observer.disconnect();resolve(value);};
                observer.observe(document.body,{childList:true,subtree:true});
                accept.onclick=()=>finish(true);cancel.onclick=()=>finish(false);
                (verb === '卸载' ? cancel : accept).focus({preventScroll:true});
            });
            accept.disabled=true;cancel.disabled=true;
        } else {
            approved=confirm('确认'+verb+' '+label+'？\n来源：'+source+'\n'+version+impact);
        }
        if (!approved) {
            this.showRemoteFeedback(host,{message:'已取消，没有执行'+verb+'。'});
            trigger?.focus({preventScroll:true});return null;
        }
        this.showRemoteFeedback(host,{message:'正在'+verb+'…'});
        const result=await this.app.invoke(command,{...args,confirmed:true,expected_sha256:preview.sha256});
        await this.waitForJob(result, host, verb);
        await this.loadInstalledProviders();
        return result;
    }

    async installProvider(providerId, repositoryUrl, version = null, host=null, trigger=null) {
        return this.remotePlan('provider_install_remote',{provider_id:providerId,repository_url:repositoryUrl,version},'安装',host,trigger);
    }

    async upgradeProvider(providerId, repositoryUrl, toVersion = null, host=null, trigger=null) {
        return this.remotePlan('provider_upgrade_remote',{provider_id:providerId,repository_url:repositoryUrl,to_version:toVersion},'升级',host,trigger);
    }

    async uninstallProvider(providerId, host=null, trigger=null) {
        return this.remotePlan('provider_uninstall_remote',{provider_id:providerId},'卸载',host,trigger);
    }

    showRemoteFeedback(host, feedback) {
        if (host && typeof drawInstallFeedback==='function') drawInstallFeedback(host,feedback);
        else if (host) host.textContent=feedback.message;
        else this.app.showNotification(feedback.message,feedback.kind==='error'?'error':'info');
    }

    async waitForJob(started, host=null, verb='处理组件') {
        if (!started.started || !started.job) throw new Error('未收到后台任务启动回执');
        while (true) {
            let status;
            try {status=await this.app.invoke('installation_status', {});}
            catch (error) {throw new Error('无法确认任务进度；不要重复启动。'+componentErrorMessage(error));}
            const job = status.jobs.find(item => item.job === started.job);
            if (!job) throw new Error('暂时无法找到安装任务；不要重复启动。请查看诊断日志。');
            if (job.state === 'completed') return;
            if (job.state !== 'running') throw new Error((job.logs || []).join('\n') || '组件任务失败；请查看诊断日志。');
            this.showRemoteFeedback(host,{message:'正在'+verb+'，请等待结果。',detail:(job.logs||[]).slice(-3).join('\n')});
            await new Promise(resolve => setTimeout(resolve, 1000));
        }
    }

    async checkHealth(providerId) {
        try {
            return await this.app.invoke('provider_health_check', {
                provider_id: providerId
            });
        } catch (error) {
            console.error(`Health check failed for ${providerId}:`, error);
            return { status: 'error', error: componentErrorMessage(error) };
        }
    }

    async loadInstalledProviders() {
        try {
            const result = await this.app.invoke('provider_installed_list', {});
            this.installedProviders = result.providers || [];
            return this.installedProviders;
        } catch (error) {
            console.error('Failed to load installed providers:', error);
            throw error;
        }
    }

    // UI Rendering

    renderRepositoryManager() {
        const container = document.createElement('div');
        container.className = 'repository-manager';

        const header = document.createElement('div');
        header.className = 'section-header';
        header.innerHTML = `
            <h3>外部组件仓库</h3>
            <button class="btn-primary" id="add-repository-btn">添加仓库</button>
            <button class="btn-secondary" id="reload-repository-btn">重新读取</button>
        `;
        container.appendChild(header);

        const list = document.createElement('div');
        list.className = 'repository-list';

        if (this.repositoryError) {
            const issue=document.createElement('p');issue.className='empty-state';
            issue.textContent='无法读取仓库列表。请重新读取。'+this.repositoryError;
            list.append(issue);
        } else if (this.repositories.length === 0) {
            list.innerHTML = '<p class="empty-state">尚未登记外部仓库。本机组件不依赖自定义仓库。</p>';
        } else {
            this.repositories.forEach(repo => {
                const item = this.renderRepositoryItem(repo);
                list.appendChild(item);
            });
        }

        container.appendChild(list);

        // Add repository dialog handler
        header.querySelector('#add-repository-btn').addEventListener('click',()=>this.showAddRepositoryDialog());
        header.querySelector('#reload-repository-btn').addEventListener('click',async()=>{
            try {await this.loadRepositories();} catch (_) {}
            this.app.renderCurrentView();
        });

        return container;
    }

    renderRepositoryItem(repo) {
        const item = document.createElement('div');
        item.className = 'repository-item';

        const info = document.createElement('div');
        info.className = 'repository-info';
        info.innerHTML = `
            <h4>${this.escapeHtml(repo.name || repo.repository_id)}</h4>
            <p class="repository-url">${this.escapeHtml(repo.url)}</p>
            <span class="badge ${repo.enabled ? 'badge-success' : 'badge-secondary'}">
                ${repo.enabled ? '已启用' : '已停用'}
            </span>
        `;

        const actions = document.createElement('div');
        actions.className = 'repository-actions';
        actions.innerHTML = `
            <button class="btn-secondary btn-sm" data-action="browse">浏览</button>
            <button class="btn-danger btn-sm" data-action="remove">取消登记</button>
        `;

        item.appendChild(info);
        item.appendChild(actions);

        // Event handlers
        actions.querySelector('[data-action="browse"]').addEventListener('click', () => {
            this.browseRepository(repo.url);
        });

        actions.querySelector('[data-action="remove"]').addEventListener('click', async () => {
            if (await this.confirmRepositoryRemoval(repo.name || repo.repository_id)) {
                try {
                    await this.removeRepository(repo.url);
                    this.app.showNotification('已取消仓库登记。', 'success');
                    this.app.renderCurrentView();
                } catch (error) {
                    this.app.showNotification(componentErrorMessage(error), 'error');
                }
            }
        });

        return item;
    }

    renderProviderMarketplace() {
        const container=document.createElement('div');container.className='provider-marketplace';
        const header=document.createElement('div');header.className='marketplace-header';
        header.innerHTML=`
            <h3>浏览可安装组件</h3>
            <div class="marketplace-controls">
                <input type="search" id="provider-search" aria-label="搜索可安装组件" placeholder="搜名称或用途" class="search-input">
                <select id="category-filter" aria-label="组件分类" class="filter-select">
                    <option value="">全部分类</option>
                    <option value="automation">自动操作</option>
                    <option value="documents">文档</option>
                    <option value="system">系统</option>
                    <option value="general">其他</option>
                </select>
                <button class="btn-primary" id="refresh-providers-btn">检查仓库</button>
                <button class="btn-secondary" id="clear-provider-filters">清除筛选</button>
            </div>
            <p class="installation-status" id="marketplace-status" aria-live="polite"></p>
        `;
        container.append(header);
        const content=document.createElement('div');content.className='marketplace-content';content.id='marketplace-content';
        container.append(content);
        const search=header.querySelector('#provider-search'), category=header.querySelector('#category-filter');
        const status=header.querySelector('#marketplace-status');
        search.value=this.filters.search;category.value=this.filters.category;
        const decorate=()=>this.paintMarketplace(content,status);
        decorate();
        header.querySelector('#refresh-providers-btn').addEventListener('click',()=>this.refreshProviderList());
        const filter=()=>{this.filters={search:search.value,category:category.value};decorate();};
        search.addEventListener('input',filter);category.addEventListener('change',filter);
        header.querySelector('#clear-provider-filters').addEventListener('click',()=>{
            search.value='';category.value='';filter();search.focus();
            if(this.marketRepository){this.marketRepository=null;this.refreshProviderList();}
        });
        return container;
    }

    paintMarketplace(content=document.getElementById('marketplace-content'),status=document.getElementById('marketplace-status')) {
        if(!content||!status)return;
        content.replaceChildren();
        const say=message=>{const n=document.createElement('p');n.className='empty-state';n.textContent=message;content.append(n);};
        status.textContent=this.marketNotice||'';
        if(this.marketRepository)status.textContent='正在浏览这个仓库：'+this.marketRepository+'。 '+status.textContent;
        if(this.marketState==='unchecked'){say('尚未检查仓库。点击「检查仓库」获取当前可安装组件。');return;}
        if(this.marketState==='loading'){say('正在检查仓库…');return;}
        if(this.marketState==='error'){say('无法读取组件列表。请重新检查仓库。'+this.marketError);return;}
        if(!this.availableProviders.length){
            say(this.marketNotice?'成功读取的仓库没有返回组件；其他仓库尚未确认。':this.repositories.length?'已检查，但没有可浏览的组件。':'尚未登记外部仓库。已有本机组件仍可在「本机组件」中使用。');
            return;
        }
        const query=this.filters.search.trim().toLowerCase();
        const filtered=this.availableProviders.filter(provider=>
            (!query||[provider.name,provider.provider_id,provider.description].join(' ').toLowerCase().includes(query))&&
            (!this.filters.category||provider.category===this.filters.category));
        status.textContent += ' 匹配 '+filtered.length+' 个组件。';
        if(!filtered.length){say('没有组件符合当前筛选。可清除筛选后重试。');return;}
        const grid=document.createElement('div');grid.className='provider-grid';
        for(const provider of filtered)grid.append(this.renderProviderCard(provider));
        content.append(grid);
    }

    renderProviderCard(provider) {
        const card = document.createElement('div');
        card.className = 'provider-card';
        if (provider.installed) {
            card.classList.add('installed');
        }

        card.innerHTML = `
            <div class="provider-card-header">
                <h4>${this.escapeHtml(provider.name)}</h4>
                ${provider.installed ? '<span class="badge badge-success">已安装</span>' : provider.installed_elsewhere ? '<span class="badge">另一来源已安装</span>' : ''}
                ${provider.upgrade_available ? '<span class="badge badge-warning">有更新</span>' : ''}
            </div>
            <div class="provider-card-body">
                <p class="provider-description">${this.escapeHtml(provider.description)}</p>
                <div class="provider-meta">
                    <span class="badge badge-info">${this.escapeHtml(provider.category)}</span>
                    <span class="version">v${this.escapeHtml(provider.latest_version)}</span>
                </div>
            </div>
            <div class="provider-card-actions">
                ${this.renderProviderActions(provider)}
            </div>
        `;

        // Add event handlers
        const actions = card.querySelector('.provider-card-actions');
        const feedback=document.createElement('div');feedback.className='component-inline-feedback';card.append(feedback);
        const record=this.remoteTasks.get(provider.provider_id);
        if (record?.feedback) this.showRemoteFeedback(feedback,record.feedback);

        if (!provider.installed) {
            const installBtn = actions.querySelector('[data-action="install"]');
            if (installBtn) {
                installBtn.addEventListener('click', async () => {
                    await this.handleInstallProvider(provider,feedback,installBtn);
                });
            }
        } else {
            if (provider.upgrade_available) {
                const upgradeBtn = actions.querySelector('[data-action="upgrade"]');
                if (upgradeBtn) {
                    upgradeBtn.addEventListener('click', async () => {
                        await this.handleUpgradeProvider(provider,feedback,upgradeBtn);
                    });
                }
            }

            const uninstallBtn = actions.querySelector('[data-action="uninstall"]');
            if (uninstallBtn) {
                uninstallBtn.addEventListener('click', async () => {
                    await this.handleUninstallProvider(provider,feedback,uninstallBtn);
                });
            }

            const healthBtn = actions.querySelector('[data-action="health"]');
            if (healthBtn) {
                healthBtn.addEventListener('click', async () => {
                    await this.handleHealthCheck(provider);
                });
            }
        }

        const detailsBtn = actions.querySelector('[data-action="details"]');
        if (detailsBtn) {
            detailsBtn.addEventListener('click', async () => {
                await this.showProviderDetails(provider, detailsBtn);
            });
        }

        return card;

    }

    renderProviderActions(provider) {
        if(provider.installed_elsewhere)return '';
        if (!provider.installed) {
            return `
                <button class="btn-primary btn-sm" data-action="install">安装</button>
                <button class="btn-secondary btn-sm" data-action="details">详情</button>
            `;
        }

        let actions = '';
        if (provider.upgrade_available) {
            actions += '<button class="btn-warning btn-sm" data-action="upgrade">升级</button>';
        }
        actions += `
            <button class="btn-secondary btn-sm" data-action="health">检查完整性</button>
            <button class="btn-danger btn-sm" data-action="uninstall">卸载</button>
            <button class="btn-secondary btn-sm" data-action="details">详情</button>
        `;

        return actions;
    }

    // Action handlers

    async performRemoteAction(provider, host, trigger, verb, operation) {
        const id=provider.provider_id;
        if(this.remoteTasks.get(id)?.busy)return;
        const task={busy:true};
        this.remoteTasks.set(id,task);
        if(trigger)trigger.disabled=true;
        this.showRemoteFeedback(host,{message:'正在读取'+verb+'计划…'});
        try {
            const result=await operation();
            if(!result)return;
            task.feedback={message:verb==='卸载'?'已卸载已登记文件。':'已'+verb+'；请在本机组件查看启用和连接状态。',kind:'success'};
            this.showRemoteFeedback(host,task.feedback);
            // Update the installed badges of the initiating card without rebuilding or scrolling the whole tab.
            const card=host?.closest('.provider-card');
            const replacement=card && this.renderProviderCard({...provider,installed:verb!=='卸载',
                upgrade_available:false,latest_version:provider.latest_version});
            if(replacement){
                if(document.activeElement===document.body || card.contains(document.activeElement)){
                    const title=replacement.querySelector('h4');title.tabIndex=-1;card.replaceWith(replacement);
                    title.focus({preventScroll:true});
                }else card.replaceWith(replacement);
            }
            this.availableProviders=this.availableProviders.map(item=>item.provider_id===id?
                {...item,installed:verb!=='卸载',upgrade_available:false}:item);
            this.marketNotice='状态已更新。可重新检查仓库获取最新版本。';
        } catch(error) {
            task.feedback={message:'没有确认'+verb+'成功。请查看详情；如后台任务可能仍运行，不要重做。',detail:componentErrorMessage(error),kind:'error'};
            this.showRemoteFeedback(host,task.feedback);
        } finally {
            task.busy=false;
            if(trigger && trigger.isConnected){trigger.disabled=false;trigger.focus({preventScroll:true});}
        }
    }

    async handleInstallProvider(provider, host, trigger) {
        return this.performRemoteAction(provider,host,trigger,'安装',()=>
            this.installProvider(provider.provider_id,provider.repository_url,null,host,trigger));
    }
    async handleUpgradeProvider(provider, host, trigger) {
        return this.performRemoteAction(provider,host,trigger,'升级',()=>
            this.upgradeProvider(provider.provider_id,provider.repository_url,null,host,trigger));
    }
    async handleUninstallProvider(provider, host, trigger) {
        return this.performRemoteAction(provider,host,trigger,'卸载',()=>
            this.uninstallProvider(provider.provider_id,host,trigger));
    }

    async handleHealthCheck(provider) {
        try {
            this.app.showNotification(`Checking ${provider.name} health...`, 'info');

            const result = await this.checkHealth(provider.provider_id);

            let message = `${provider.name || provider.provider_id}：${result.status === 'healthy' ? '已核对安装文件' : '未通过或无法核对'}\n`;
            if (result.scope === 'installation_integrity') message += '仅核对安装文件；实际 MCP 连接状态请查看本机组件。\n';
            if (result.checks) {
                message += '\nChecks:\n';
                for (const [check, passed] of Object.entries(result.checks)) {
                    message += `  ${check}: ${passed ? '✓' : '✗'}\n`;
                }
            }

            alert(message);
        } catch (error) {
            this.app.showNotification(`Health check failed: ${componentErrorMessage(error)}`, 'error');
        }
    }

    async showProviderDetails(provider, opener = document.activeElement) {
        const request = Symbol();
        this.detailsRequest = request;
        const stillRelevant = () => this.detailsRequest === request && opener?.isConnected
            && !opener.closest('.hidden, [hidden]') && document.activeElement === opener;
        try {
            const details = await this.getProviderDetails(
                provider.provider_id,
                provider.repository_url
            );

            if (stillRelevant()) this.renderProviderDetailsDialog(details, provider, opener);
        } catch (error) {
            if (stillRelevant()) this.app.showNotification('无法读取组件详情：'+componentErrorMessage(error), 'error');
        }
    }

    renderProviderDetailsDialog(details, provider, opener) {
        const dialog = document.createElement('dialog');
        dialog.className = 'modal-overlay';

        dialog.innerHTML = `
            <div class="modal-content modal-large">
                <div class="modal-header">
                    <h2>${this.escapeHtml(details.name)}</h2>
                    <button class="modal-close">&times;</button>
                </div>
                <div class="modal-body">
                    <div class="provider-details">
                        <section class="detail-section">
                            <h3>Information</h3>
                            <table class="detail-table">
                                <tr><td>ID:</td><td>${this.escapeHtml(details.provider_id)}</td></tr>
                                <tr><td>Author:</td><td>${this.escapeHtml(details.author)}</td></tr>
                                <tr><td>License:</td><td>${this.escapeHtml(details.license)}</td></tr>
                                <tr><td>Category:</td><td>${this.escapeHtml(details.category)}</td></tr>
                                <tr><td>Min PLA Version:</td><td>${this.escapeHtml(details.minimum_pla_version)}</td></tr>
                            </table>
                        </section>

                        <section class="detail-section">
                            <h3>Description</h3>
                            <p>${this.escapeHtml(details.description)}</p>
                        </section>

                        ${details.homepage ? `
                            <section class="detail-section">
                                <h3>Homepage</h3>
                                <a href="${this.escapeHtml(details.homepage)}" target="_blank">${this.escapeHtml(details.homepage)}</a>
                            </section>
                        ` : ''}

                        <section class="detail-section">
                            <h3>Available Versions</h3>
                            <div class="version-list">
                                ${details.versions.map(v => `
                                    <div class="version-item ${v.deprecated ? 'deprecated' : ''}">
                                        <span class="version-number">v${this.escapeHtml(v.version)}</span>
                                        <span class="badge badge-${this.getStabilityClass(v.stability)}">${this.escapeHtml(v.stability)}</span>
                                        ${v.breaking_changes ? '<span class="badge badge-danger">Breaking</span>' : ''}
                                        ${v.deprecated ? '<span class="badge badge-secondary">Deprecated</span>' : ''}
                                        <p class="version-changelog">${this.escapeHtml(v.changelog)}</p>
                                    </div>
                                `).join('')}
                            </div>
                        </section>

                        ${details.installed ? `
                            <section class="detail-section">
                                <h3>Installation Status</h3>
                                <p>Installed version: <strong>v${this.escapeHtml(details.installed_version)}</strong></p>
                                <p>State: <span class="badge">${this.escapeHtml(details.installed_state)}</span></p>
                            </section>
                        ` : ''}
                    </div>
                </div>
                <div class="modal-footer">
                    <button class="btn-secondary" id="close-details">关闭</button>
                </div>
            </div>
        `;

        this.openModal(dialog, '#close-details', opener);
    }

    openModal(dialog, safeSelector, opener = document.activeElement) {
        const content = dialog.querySelector('.modal-content');
        const heading = content.querySelector('h2');
        heading.id = 'component-modal-title';
        dialog.setAttribute('aria-labelledby', heading.id);
        const dismiss = dialog.querySelector('.modal-close');
        dismiss.setAttribute('aria-label', '关闭');
        dialog.addEventListener('close', () => {
            dialog.remove();
            if (opener?.isConnected) opener.focus();
            else document.querySelector('#add-repository-btn, nav [aria-current="page"]')?.focus();
        }, {once:true});
        dismiss.addEventListener('click', () => dialog.close());
        content.querySelector('#close-details, #cancel-add-repo')?.addEventListener('click', () => dialog.close());
        dialog.addEventListener('click', event => {
            if (event.target === dialog) dialog.close();
        });
        dialog.addEventListener('keydown', event => {
            if (event.key !== 'Tab') return;
            const items = [...content.querySelectorAll('button, input, select, textarea, a[href]')]
                .filter(el => !el.disabled && el.getClientRects().length);
            if (!items.length) return;
            const index = items.indexOf(document.activeElement);
            if (event.shiftKey ? index <= 0 : index < 0 || index === items.length - 1) {
                event.preventDefault();
                items[event.shiftKey ? items.length - 1 : 0].focus();
            }
        });
        document.body.appendChild(dialog);
        dialog.showModal();
        dialog.querySelector(safeSelector)?.focus();
    }

    confirmRepositoryRemoval(name) {
        const dialog = document.createElement('dialog');
        dialog.className = 'modal-overlay';
        dialog.innerHTML = `
            <div class="modal-content">
                <div class="modal-header"><h2>取消登记仓库？</h2><button class="modal-close" type="button">×</button></div>
                <div class="modal-body"><p id="remove-repository-warning"></p></div>
                <div class="modal-footer"><button id="cancel-add-repo" type="button">保留仓库</button>
                    <button id="confirm-remove-repo" type="button" class="btn-danger">取消登记</button></div>
            </div>`;
        dialog.querySelector('#remove-repository-warning').textContent = '「' + name + '」将从仓库列表移除，不会卸载已经安装的组件。';
        return new Promise(resolve => {
            dialog.querySelector('#confirm-remove-repo').onclick = () => dialog.close('remove');
            dialog.addEventListener('close', () => resolve(dialog.returnValue === 'remove'), {once:true});
            this.openModal(dialog, '#cancel-add-repo');
        });
    }

    showAddRepositoryDialog() {
        const dialog = document.createElement('dialog');
        dialog.className = 'modal-overlay';

        dialog.innerHTML = `
            <div class="modal-content">
                <div class="modal-header">
                    <h2>添加组件仓库</h2>
                    <button class="modal-close">&times;</button>
                </div>
                <div class="modal-body">
                    <form id="add-repository-form">
                        <div class="form-group">
                            <label for="repo-url">仓库地址（必填）</label>
                            <input type="text" id="repo-url" required aria-describedby="repo-url-error"
                                   placeholder="https://example.com/pla-providers or file:///path/to/repo"
                                   class="form-input">
                            <small>支持 HTTPS 地址或本机 file:// 地址。</small>
                            <p id="repo-url-error" class="form-error" role="alert"></p>
                        </div>
                        <div class="form-group">
                            <label for="repo-name">显示名称（可选）</label>
                            <input type="text" id="repo-name"
                                   placeholder="留空时使用仓库名称"
                                   class="form-input">
                        </div>
                        <div class="form-group">
                            <label>
                                <input type="checkbox" id="repo-enabled" checked>
                                登记后启用此仓库
                            </label>
                        </div>
                    </form>
                </div>
                <div class="modal-footer">
                    <button class="btn-secondary" id="cancel-add-repo">取消</button>
                    <button class="btn-primary" id="confirm-add-repo">添加仓库</button>
                </div>
            </div>
        `;

        this.openModal(dialog, '#repo-url');
        const urlInput = dialog.querySelector('#repo-url');
        const hint = dialog.querySelector('#repo-url-error');
        const showError = message => {
            hint.textContent = message;
            urlInput.setAttribute('aria-invalid', 'true');
            urlInput.focus({preventScroll:true});
            hint.scrollIntoView({block:'nearest'});
        };
        urlInput.addEventListener('input', () => {
            hint.textContent = '';
            urlInput.removeAttribute('aria-invalid');
        });
        const submit = dialog.querySelector('#confirm-add-repo');
        submit.addEventListener('click', async () => {
            if (submit.disabled) return;
            const url = dialog.querySelector('#repo-url').value.trim();
            const name = dialog.querySelector('#repo-name').value.trim();
            const enabled = dialog.querySelector('#repo-enabled').checked;

            if (!url) {
                showError('请填写仓库地址。');
                return;
            }

            submit.disabled = true;
            try {
                await this.addRepository(url, name, enabled);
                this.app.showNotification('已登记仓库。', 'success');
                if (dialog.open) dialog.close();
                this.app.renderCurrentView();
            } catch (error) {
                if (dialog.open) showError(componentErrorMessage(error));
                else this.app.showNotification(componentErrorMessage(error), 'error');
            } finally {
                submit.disabled = false;
            }
        });

    }

    async browseRepository(url) {
        this.marketRepository=url;
        this.marketState='loading';
        this.app.currentView='marketplace';
        this.app.renderCurrentView();
        await this.refreshProviderList();
    }

    async refreshProviderList() {
        const currentRequest=Symbol();
        this.marketRequest=currentRequest;
        this.marketState='loading';this.marketError='';this.marketNotice='';
        this.paintMarketplace();
        try {
            const args=this.marketRepository?{repository_url:this.marketRepository}:{};
            const result=await this.app.invoke('provider_discover',args);
            if(this.marketRequest!==currentRequest)return;
            if(!Array.isArray(result?.providers))throw new Error('未收到组件列表');
            this.availableProviders=result.providers;
            const checked=result.repository_checks;
            this.marketState=checked?.failed && !checked.succeeded?'error':'ready';
            this.marketError=this.marketState==='error'?'所有已检查仓库都读取失败。':'';
            this.marketNotice=checked?.failed && checked.succeeded ? '部分仓库读取失败；列表只含已成功读取的仓库。' : '';
        } catch (error) {
            if(this.marketRequest!==currentRequest)return;
            this.marketError=componentErrorMessage(error);
            this.marketState='error';
        }
        this.paintMarketplace();
    }

    // Utility methods

    escapeHtml(text) {
        if (!text) return '';
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }

    getStabilityClass(stability) {
        switch (stability) {
            case 'stable': return 'success';
            case 'beta': return 'warning';
            case 'alpha': return 'danger';
            default: return 'secondary';
        }
    }
}

// Export for use in main app
if (typeof module !== 'undefined' && module.exports) {
    module.exports = ComponentManager;
}
