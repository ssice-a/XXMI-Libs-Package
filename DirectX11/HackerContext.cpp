// Wrapper for the ID3D11DeviceContext1.
//
// Object				OS				D3D11 version	Feature level
// ID3D11DeviceContext	Win7			11.0			11.0
// ID3D11DeviceContext1	Platform update	11.1			11.1
// ID3D11DeviceContext2	Win8.1			11.2
// ID3D11DeviceContext3					11.3

// This gives us access to every D3D11 call for a Context, and override the pieces needed.
// Hierarchy:
//  HackerContext <- ID3D11DeviceContext1 <- ID3D11DeviceContext <- ID3D11DeviceChild <- IUnknown

#include "Hunting.h"

//#include "HookedContext.h"

#include "log.h"
#include "Globals.h"

#include "HackerDevice.h"
#include "D3D11Wrapper.h"
//#include "ResourceHash.h"
//#include "Override.h"
#include "ShaderRegex.h"
#include "FrameAnalysis.h"
#include "profiling.h"

// -----------------------------------------------------------------------------------------------

HackerContext* HackerContextFactory(ID3D11Device1 *pDevice1, ID3D11DeviceContext1 *pContext1)
{
	// We can either create a straight HackerContext, or a souped up
	// FrameAnalysisContext that provides more functionality, at the cost
	// of a slight performance penalty that may marginally (1fps) reduces
	// the framerate in CPU bound games. We can't change this decision
	// later, so we need to decide here and now which it will be, and a
	// game restart will be required to change this.
	//
	// FrameAnalysisContext provides two similar, but separate features -
	// it provides the frame analysis log activated with the F8 key, and
	// can log all calls on the context to the debug log. Therefore, if
	// debug logging is enabled we clearly need the FrameAnalysisContext.
	//
	// Without the debug log we use hunting to decide whether to use the
	// FrameAnalysisContext or not - generally speaking we aim to allow
	// most of the d3dx.ini options to be changed live (where possible) if
	// hunting is enabled (=1 or 2), and that includes enabling and
	// disabling frame analysis on the fly, so if we keyed this off
	// analyse_frame instead of hunting we would be preventing that for no
	// good reason.
	//
	// It's also worth remembering that the frame_analysis key binding only
	// works when hunting=1 (partially as a safety measure, partially
	// because frame analysis resource dumping still has some dependencies
	// on stat collection), so G->hunting is already a pre-requisite for
	// frame analysis:
	if (G->hunting || gLogDebug) {
		LogInfo("  Creating FrameAnalysisContext\n");
		return new FrameAnalysisContext(pDevice1, pContext1);
	}

	LogInfo("  Creating HackerContext - frame analysis log will not be available\n");
	return new HackerContext(pDevice1, pContext1);
}

HackerContext::HackerContext(ID3D11Device1 *pDevice1, ID3D11DeviceContext1 *pContext1)
{
	mOrigDevice1 = pDevice1;
	mOrigContext1 = pContext1;
	mRealOrigContext1 = pContext1;
	mHackerDevice = NULL;

	memset(mCurrentVertexBuffers, 0, sizeof(mCurrentVertexBuffers));
	mCurrentIndexBuffer = 0;
	memset(mCurrentVertexBuffersBindings, 0, sizeof(mCurrentVertexBuffersBindings));
	memset(&mCurrentIndexBufferBinding, 0, sizeof(mCurrentIndexBufferBinding));
	memset(mFastCurrentVSSRV, 0, sizeof(mFastCurrentVSSRV));
	memset(mFastCurrentPSSRV, 0, sizeof(mFastCurrentPSSRV));
	memset(mCollectorCurrentCSSRV, 0, sizeof(mCollectorCurrentCSSRV));
	memset(mCollectorCurrentCSUAV, 0, sizeof(mCollectorCurrentCSUAV));
	memset(mCollectorCurrentCSCB, 0, sizeof(mCollectorCurrentCSCB));
	mCollectorPaused = false;
	mFastDynamicResourceSlotActive = false;
	mFastDynamicResourceSlot = 0;
	mFastTextureRestoreContext = NULL;
	mFastDynamicResourceMappingFrameNo = 0;
	mCurrentVertexShader = 0;
	mCurrentVertexShaderHandle = NULL;
	mCurrentPixelShader = 0;
	mCurrentPixelShaderHandle = NULL;
	mCurrentComputeShader = 0;
	mCurrentComputeShaderHandle = NULL;
	mCurrentGeometryShader = 0;
	mCurrentGeometryShaderHandle = NULL;
	mCurrentDomainShader = 0;
	mCurrentDomainShaderHandle = NULL;
	mCurrentHullShader = 0;
	mCurrentHullShaderHandle = NULL;
	mCurrentDepthTarget = NULL;
	mCurrentPSUAVStartSlot = 0;
	mCurrentPSNumUAVs = 0;
}

HackerContext::~HackerContext()
{
	ClearFastDynamicResourceMappings();
}


// Save the corresponding HackerDevice, as we need to use it periodically to get
// access to the StereoParams.

void HackerContext::SetHackerDevice(HackerDevice *pDevice)
{
	mHackerDevice = pDevice;
}

HackerDevice* HackerContext::GetHackerDevice()
{
	return mHackerDevice;
}

void HackerContext::ResetRuntimeStateForConfigReload()
{
	memset(mCurrentVertexBuffers, 0, sizeof(mCurrentVertexBuffers));
	mCurrentIndexBuffer = 0;
	memset(mCurrentVertexBuffersBindings, 0, sizeof(mCurrentVertexBuffersBindings));
	memset(&mCurrentIndexBufferBinding, 0, sizeof(mCurrentIndexBufferBinding));
	memset(mFastCurrentVSSRV, 0, sizeof(mFastCurrentVSSRV));
	memset(mFastCurrentPSSRV, 0, sizeof(mFastCurrentPSSRV));
	memset(mCollectorCurrentCSSRV, 0, sizeof(mCollectorCurrentCSSRV));
	memset(mCollectorCurrentCSUAV, 0, sizeof(mCollectorCurrentCSUAV));
	memset(mCollectorCurrentCSCB, 0, sizeof(mCollectorCurrentCSCB));
	mCollectorPaused = false;
	mFastDynamicResourceSlotActive = false;
	mFastDynamicResourceSlot = 0;
	mFastTextureRestoreContext = NULL;
	mFastDynamicResourceMappingFrameNo = 0;
	ClearFastDynamicResourceMappings();
	mCurrentRenderTargets.clear();
	mCurrentDepthTarget = NULL;
	mCurrentPSUAVStartSlot = 0;
	mCurrentPSNumUAVs = 0;
}

// Returns the "real" DirectX object. Note that if hooking is enabled calls
// through this object will go back into 3DMigoto, which would then subject
// them to extra logging and any processing 3DMigoto applies, which may be
// undesirable in some cases. This used to cause a crash if a command list
// issued a draw call, since that would then trigger the command list and
// recurse until the stack ran out:
ID3D11DeviceContext1* HackerContext::GetPossiblyHookedOrigContext1(void)
{
	return mRealOrigContext1;
}

// Use this one when you specifically don't want calls through this object to
// ever go back into 3DMigoto. If hooking is disabled this is identical to the
// above, but when hooking this will be the trampoline object instead:
ID3D11DeviceContext1* HackerContext::GetPassThroughOrigContext1(void)
{
	return mOrigContext1;
}

void HackerContext::HookContext()
{
	// This will install hooks in the original context (if they have not
	// already been installed from a prior context) which will call the
	// equivalent function in this HackerContext. It returns a trampoline
	// interface which we use in place of mOrigContext1 to call the real
	// original context, thereby side stepping the problem that calling the
	// old mOrigContext1 would be hooked and call back into us endlessly:
	mOrigContext1 = hook_context(mOrigContext1, this);
}

// -----------------------------------------------------------------------------


// Records the hash of this shader resource view for later lookup. Returns the
// handle to the resource, but be aware that it no longer has a reference and
// should only be used for map lookups.
ID3D11Resource* HackerContext::RecordResourceViewStats(ID3D11View *view, std::set<uint32_t> *resource_info)
{
	ID3D11Resource *resource = NULL;
	uint32_t orig_hash = 0;

	if (!view)
		return NULL;

	view->GetResource(&resource);
	if (!resource)
		return NULL;

	EnterCriticalSectionPretty(&G->mCriticalSection);

		// We are using the original resource hash for stat collection - things
		// get tricky otherwise
		orig_hash = GetOrigResourceHash(resource);

		resource->Release();

		if (orig_hash)
			resource_info->insert(orig_hash);

	LeaveCriticalSection(&G->mCriticalSection);

	return resource;
}

static ResourceSnapshot SnapshotResource(ID3D11Resource *handle)
{
	uint32_t hash = 0, orig_hash = 0;

	ResourceHandleInfo *info = GetResourceHandleInfo(handle);
	if (info) {
		hash = info->hash;
		orig_hash = info->orig_hash;
	}

	return ResourceSnapshot(handle, hash, orig_hash);
}

void HackerContext::_RecordShaderResourceUsage(ShaderInfoData *shader_info, ID3D11ShaderResourceView *views[D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT])
{
	ID3D11Resource *resource;
	int i;

	for (i = 0; i < D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT; i++) {
		if (views[i]) {
			resource = RecordResourceViewStats(views[i], &G->mShaderResourceInfo);
			if (resource)
				shader_info->ResourceRegisters[i].insert(SnapshotResource(resource));
			views[i]->Release();
		}
	}
}

void HackerContext::RecordPeerShaders(std::set<UINT64> *PeerShaders, UINT64 this_shader_hash)
{
	if (mCurrentVertexShader && mCurrentVertexShader != this_shader_hash)
		PeerShaders->insert(mCurrentVertexShader);

	if (mCurrentHullShader && mCurrentHullShader != this_shader_hash)
		PeerShaders->insert(mCurrentHullShader);

	if (mCurrentDomainShader && mCurrentDomainShader != this_shader_hash)
		PeerShaders->insert(mCurrentDomainShader);

	if (mCurrentGeometryShader && mCurrentGeometryShader != this_shader_hash)
		PeerShaders->insert(mCurrentGeometryShader);

	if (mCurrentPixelShader && mCurrentPixelShader != this_shader_hash)
		PeerShaders->insert(mCurrentPixelShader);
}


template <void (__stdcall ID3D11DeviceContext::*GetShaderResources)(THIS_
		UINT StartSlot,
		UINT NumViews,
		ID3D11ShaderResourceView **ppShaderResourceViews)>
void HackerContext::RecordShaderResourceUsage(std::map<UINT64, ShaderInfoData> &ShaderInfo, UINT64 currentShader)
{
	ID3D11ShaderResourceView *views[D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT];
	ShaderInfoData *info;

	(mOrigContext1->*GetShaderResources)(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT, views);

	EnterCriticalSectionPretty(&G->mCriticalSection);

		info = &ShaderInfo[currentShader];
		_RecordShaderResourceUsage(info, views);
		RecordPeerShaders(&info->PeerShaders, currentShader);

	LeaveCriticalSection(&G->mCriticalSection);
}

void HackerContext::RecordGraphicsShaderStats()
{
	ID3D11UnorderedAccessView *uavs[D3D11_1_UAV_SLOT_COUNT]; // DX11: 8, DX11.1: 64
	UINT selectedRenderTargetPos;
	ShaderInfoData *info;
	ID3D11Resource *resource;
	UINT i;
	Profiling::State profiling_state;

	if (Profiling::mode == Profiling::Mode::SUMMARY)
		Profiling::start(&profiling_state);

	if (mCurrentVertexShader) {
		RecordShaderResourceUsage<&ID3D11DeviceContext::VSGetShaderResources>
			(G->mVertexShaderInfo, mCurrentVertexShader);
	}

	if (mCurrentHullShader) {
		RecordShaderResourceUsage<&ID3D11DeviceContext::HSGetShaderResources>
			(G->mHullShaderInfo, mCurrentHullShader);
	}

	if (mCurrentDomainShader) {
		RecordShaderResourceUsage<&ID3D11DeviceContext::DSGetShaderResources>
			(G->mDomainShaderInfo, mCurrentDomainShader);
	}

	if (mCurrentGeometryShader) {
		RecordShaderResourceUsage<&ID3D11DeviceContext::GSGetShaderResources>
			(G->mGeometryShaderInfo, mCurrentGeometryShader);
	}

	if (mCurrentPixelShader) {
		// This API is poorly designed, because we have to know the
		// current UAV start slot.
		OMGetRenderTargetsAndUnorderedAccessViews(0, NULL, NULL, mCurrentPSUAVStartSlot, mCurrentPSNumUAVs, uavs);

		RecordShaderResourceUsage<&ID3D11DeviceContext::PSGetShaderResources>
			(G->mPixelShaderInfo, mCurrentPixelShader);

		EnterCriticalSectionPretty(&G->mCriticalSection);
			info = &G->mPixelShaderInfo[mCurrentPixelShader];

			for (selectedRenderTargetPos = 0; selectedRenderTargetPos < mCurrentRenderTargets.size(); ++selectedRenderTargetPos) {
				if (selectedRenderTargetPos >= info->RenderTargets.size())
					info->RenderTargets.push_back(std::set<ResourceSnapshot>());

				info->RenderTargets[selectedRenderTargetPos].insert(SnapshotResource(mCurrentRenderTargets[selectedRenderTargetPos]));
			}

			if (mCurrentDepthTarget)
				info->DepthTargets.insert(SnapshotResource(mCurrentDepthTarget));

			if (mCurrentPSNumUAVs) {
				for (i = 0; i < mCurrentPSNumUAVs; i++) {
					if (uavs[i]) {
						resource = RecordResourceViewStats(uavs[i], &G->mUnorderedAccessInfo);
						if (resource)
							info->UAVs[i + mCurrentPSUAVStartSlot].insert(SnapshotResource(resource));

						uavs[i]->Release();
					}
				}
			}
		LeaveCriticalSection(&G->mCriticalSection);
	}

	if (Profiling::mode == Profiling::Mode::SUMMARY)
		Profiling::end(&profiling_state, &Profiling::stat_overhead);
}

void HackerContext::RecordComputeShaderStats()
{
	ID3D11ShaderResourceView *srvs[D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT];
	ID3D11UnorderedAccessView *uavs[D3D11_1_UAV_SLOT_COUNT]; // DX11: 8, DX11.1: 64
	ShaderInfoData *info;
	D3D_FEATURE_LEVEL level = mOrigDevice1->GetFeatureLevel();
	UINT num_uavs = (level >= D3D_FEATURE_LEVEL_11_1 ? D3D11_1_UAV_SLOT_COUNT : D3D11_PS_CS_UAV_REGISTER_COUNT);
	ID3D11Resource *resource;
	UINT i;
	Profiling::State profiling_state;

	if (Profiling::mode == Profiling::Mode::SUMMARY)
		Profiling::start(&profiling_state);

	mOrigContext1->CSGetShaderResources(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT, srvs);
	mOrigContext1->CSGetUnorderedAccessViews(0, num_uavs, uavs);

	EnterCriticalSectionPretty(&G->mCriticalSection);

		info = &G->mComputeShaderInfo[mCurrentComputeShader];
		_RecordShaderResourceUsage(info, srvs);

		for (i = 0; i < num_uavs; i++) {
			if (uavs[i]) {
				resource = RecordResourceViewStats(uavs[i], &G->mUnorderedAccessInfo);
				if (resource)
					info->UAVs[i].insert(SnapshotResource(resource));

				uavs[i]->Release();
			}
		}

		if (Profiling::mode == Profiling::Mode::SUMMARY)
			Profiling::end(&profiling_state, &Profiling::stat_overhead);

	LeaveCriticalSection(&G->mCriticalSection);
}

void HackerContext::RecordRenderTargetInfo(ID3D11RenderTargetView *target, UINT view_num)
{
	D3D11_RENDER_TARGET_VIEW_DESC desc;
	ID3D11Resource *resource = NULL;
	uint32_t orig_hash = 0;

	target->GetDesc(&desc);

	LogDebug("  View #%d, Format = %d, Is2D = %d\n",
		view_num, desc.Format, D3D11_RTV_DIMENSION_TEXTURE2D == desc.ViewDimension);

	target->GetResource(&resource);
	if (!resource)
		return;

	EnterCriticalSectionPretty(&G->mCriticalSection);

		// We are using the original resource hash for stat collection - things
		// get tricky otherwise
		orig_hash = GetOrigResourceHash((ID3D11Texture2D *)resource);

		resource->Release();

		if (!resource)
			goto out_unlock;

		mCurrentRenderTargets.push_back(resource);
		G->mVisitedRenderTargets.insert(resource);
		G->mRenderTargetInfo.insert(orig_hash);

out_unlock:
	LeaveCriticalSection(&G->mCriticalSection);
}

void HackerContext::RecordDepthStencil(ID3D11DepthStencilView *target)
{
	D3D11_DEPTH_STENCIL_VIEW_DESC desc;
	ID3D11Resource *resource = NULL;
	uint32_t orig_hash = 0;

	if (!target)
		return;

	target->GetResource(&resource);
	if (!resource)
		return;

	target->GetDesc(&desc);

	EnterCriticalSectionPretty(&G->mCriticalSection);

		// We are using the original resource hash for stat collection - things
		// get tricky otherwise
		orig_hash = GetOrigResourceHash(resource);

		resource->Release();

		mCurrentDepthTarget = resource;
		G->mDepthTargetInfo.insert(orig_hash);

	LeaveCriticalSection(&G->mCriticalSection);
}

ID3D11VertexShader* HackerContext::SwitchVSShader(ID3D11VertexShader *shader)
{

	ID3D11VertexShader *pVertexShader;
	ID3D11ClassInstance *pClassInstances;
	UINT NumClassInstances = 0, i;

	// We can possibly save the need to get the current shader by saving the ClassInstances
	mOrigContext1->VSGetShader(&pVertexShader, &pClassInstances, &NumClassInstances);
	mOrigContext1->VSSetShader(shader, &pClassInstances, NumClassInstances);

	for (i = 0; i < NumClassInstances; i++)
		pClassInstances[i].Release();

	return pVertexShader;
}

ID3D11PixelShader* HackerContext::SwitchPSShader(ID3D11PixelShader *shader)
{

	ID3D11PixelShader *pPixelShader;
	ID3D11ClassInstance *pClassInstances;
	UINT NumClassInstances = 0, i;

	// We can possibly save the need to get the current shader by saving the ClassInstances
	mOrigContext1->PSGetShader(&pPixelShader, &pClassInstances, &NumClassInstances);
	mOrigContext1->PSSetShader(shader, &pClassInstances, NumClassInstances);

	for (i = 0; i < NumClassInstances; i++)
		pClassInstances[i].Release();

	return pPixelShader;
}

#define ENABLE_LEGACY_FILTERS 1
void HackerContext::ProcessShaderOverride(ShaderOverride *shaderOverride, bool isPixelShader, DrawContext *data)
{
	bool use_orig = false;

	LogDebug("  override found for shader\n");

	// We really want to start deprecating all the old filters and switch
	// to using the command list for much greater flexibility. This if()
	// will be optimised out by the compiler, but is here to remind anyone
	// looking at this that we don't want to extend this code further.
	if (ENABLE_LEGACY_FILTERS) {
		// Deprecated: The texture filtering support in the command
		// list can match oD for the depth buffer, which will return
		// negative zero -0.0 if no depth buffer is assigned.
		if (shaderOverride->depth_filter != DepthBufferFilter::NONE) {
			ID3D11DepthStencilView *pDepthStencilView = NULL;

			mOrigContext1->OMGetRenderTargets(0, NULL, &pDepthStencilView);

			// Remember - we are NOT switching to the original shader when the condition is true
			if (shaderOverride->depth_filter == DepthBufferFilter::DEPTH_ACTIVE && !pDepthStencilView) {
				use_orig = true;
			}
			else if (shaderOverride->depth_filter == DepthBufferFilter::DEPTH_INACTIVE && pDepthStencilView) {
				use_orig = true;
			}

			if (pDepthStencilView)
				pDepthStencilView->Release();

			// TODO: Add alternate filter type where the depth
			// buffer state is passed as an input to the shader
		}
	}

	RunCommandList(mHackerDevice, this, &shaderOverride->command_list, &data->call_info, false);

	if (ENABLE_LEGACY_FILTERS) {
		// Deprecated since the logic can be moved into the shaders with far more flexibility
		if (use_orig) {
			if (isPixelShader) {
				ShaderReplacementMap::iterator i = lookup_original_shader(mCurrentPixelShaderHandle);
				if (i != G->mOriginalShaders.end())
					data->oldPixelShader = SwitchPSShader((ID3D11PixelShader*)i->second);
			}
			else {
				ShaderReplacementMap::iterator i = lookup_original_shader(mCurrentVertexShaderHandle);
				if (i != G->mOriginalShaders.end())
					data->oldVertexShader = SwitchVSShader((ID3D11VertexShader*)i->second);
			}
		}
	}
}

// This function will run the ShaderRegex engine to automatically patch shaders
// on the fly and/or insert command lists on the fly. This may seem like a
// slightly unusual place to run this, but the reason is because of another
// upcoming feature that may decide to patch shaders at the last possible
// moment once the pipeline state is known, and this is the best point to do
// that. Later we can look into running the ShaderRegex engine earlier (at
// least on initial load when not hunting), but for now to keep things simpler
// we will do all the auto patching from one place.
//
// We do want to avoid replacing a shader that has already been replaced from
// ShaderFixes, either at shader creation time, or dynamically by the
// mReloadedShaders map - user replaced shaders should always take priority
// over automatically replaced shaders.
template <class ID3D11Shader,
	void (__stdcall ID3D11DeviceContext::*GetShaderVS2013BUGWORKAROUND)(ID3D11Shader**, ID3D11ClassInstance**, UINT*),
	void (__stdcall ID3D11DeviceContext::*SetShaderVS2013BUGWORKAROUND)(ID3D11Shader*, ID3D11ClassInstance*const*, UINT),
	HRESULT (__stdcall ID3D11Device::*CreateShader)(const void*, SIZE_T, ID3D11ClassLinkage*, ID3D11Shader**)
>
void HackerContext::DeferredShaderReplacement(ID3D11DeviceChild *shader, UINT64 hash, wchar_t *shader_type)
{
	ID3D11Shader *orig_shader = NULL, *patched_shader = NULL;
	ID3D11ClassInstance *class_instances[256];
	ShaderReloadMap::iterator orig_info_i;
	OriginalShaderInfo *orig_info = NULL;
	UINT num_instances = 0;
	string asm_text;
	bool patch_regex = false;
	HRESULT hr;
	unsigned i;
	wstring tagline(L"//");
	vector<byte> patched_bytecode;
	vector<char> asm_vector;

	EnterCriticalSectionPretty(&G->mCriticalSection);

	// Faster than catching an out_of_range exception from .at():
	orig_info_i = lookup_reloaded_shader(shader);
	if (orig_info_i == G->mReloadedShaders.end())
		goto out_drop;
	orig_info = &orig_info_i->second;

	if (!orig_info->deferred_replacement_candidate || orig_info->deferred_replacement_processed)
		goto out_drop;

	// Remember that we have analysed this one so we don't check it again
	// (until config reload) regardless of whether we patch it or not:
	orig_info->deferred_replacement_processed = true;

	switch (load_shader_regex_cache(hash, shader_type, &patched_bytecode, &tagline)) {
	case ShaderRegexCache::NO_MATCH:
		LogInfo("%S %016I64x has cached ShaderRegex miss\n", shader_type, hash);
		goto out_drop;
	case ShaderRegexCache::MATCH:
		LogInfo("Loaded %S %016I64x command list from ShaderRegex cache\n", shader_type, hash);
		goto out_drop;
	case ShaderRegexCache::PATCH:
		LogInfo("Loaded %S %016I64x bytecode from ShaderRegex cache\n", shader_type, hash);
		break;
	case ShaderRegexCache::NO_CACHE:
		LogInfo("Performing deferred shader analysis on %S %016I64x...\n", shader_type, hash);

		asm_text = BinaryToAsmText(orig_info->byteCode->GetBufferPointer(),
				orig_info->byteCode->GetBufferSize(),
				G->patch_cb_offsets,
				G->disassemble_undecipherable_custom_data);
		if (asm_text.empty())
			goto out_drop;

		try {
			patch_regex = apply_shader_regex_groups(&asm_text, shader_type, &orig_info->shaderModel, hash, &tagline);
		} catch (...) {
			LogInfo("    *** Exception while patching shader\n");
			goto out_drop;
		}

		if (!patch_regex) {
			LogInfo("Patch did not apply\n");
			goto out_drop;
		}

		// No longer logging this since we can output to ShaderFixes
		// via hunting if marking_actions = regex, or it could be
		// disassembled from the regex cache with cmd_Decompiler
		// LogInfo("Patched Shader:\n%s\n", asm_text.c_str());

		asm_vector.assign(asm_text.begin(), asm_text.end());

		try {
			vector<AssemblerParseError> parse_errors;
			hr = AssembleFluganWithSignatureParsing(&asm_vector, &patched_bytecode, &parse_errors);
			if (FAILED(hr)) {
				LogInfo("    *** Assembling patched shader failed\n");
				goto out_drop;
			}
			// Parse errors are currently being treated as non-fatal on
			// creation time replacement and ShaderRegex for backwards
			// compatibility (live shader reload is fatal).
			for (auto &parse_error : parse_errors)
				LogOverlayW(LOG_NOTICE, L"%016I64x-%ls %ls: %S\n",
						hash, shader_type, tagline.c_str(), parse_error.what());
		} catch (const exception &e) {
			LogOverlayW(LOG_WARNING, L"Error assembling ShaderRegex patched %016I64x-%ls\n%ls\n%S\n",
					hash, shader_type, tagline.c_str(), e.what());
			goto out_drop;
		}

		save_shader_regex_cache_bin(hash, shader_type, &patched_bytecode);
	}

	hr = (mOrigDevice1->*CreateShader)(patched_bytecode.data(), patched_bytecode.size(),
			orig_info->linkage, &patched_shader);
	CleanupShaderMaps(patched_shader);
	if (FAILED(hr)) {
		LogInfo("    *** Creating replacement shader failed\n");
		goto out_drop;
	}

	// Update replacement map so we don't have to repeat this process.
	// Not updating the bytecode in the replaced shader map - we do that
	// elsewhere, but I think that is a bug. Need to untangle that first.
	if (orig_info->replacement)
		orig_info->replacement->Release();
	orig_info->replacement = patched_shader;
	orig_info->infoText = tagline;

	// Now that we've finished updating our data structures we can drop the
	// critical section before calling into DirectX to bind the replacement
	// shader. This was necessary to avoid a deadlock with the resource
	// release tracker, but that now uses a different lock.
	LeaveCriticalSection(&G->mCriticalSection);

	// And bind the replaced shader in time for this draw call:
	// VSBUGWORKAROUND: VS2013 toolchain has a bug that mistakes a member
	// pointer called "SetShader" for the SetShader we have in
	// HackerContext, even though the member pointer we were passed very
	// clearly points to a member function of ID3D11DeviceContext. VS2015
	// toolchain does not suffer from this bug.
	(mOrigContext1->*GetShaderVS2013BUGWORKAROUND)(&orig_shader, class_instances, &num_instances);
	(mOrigContext1->*SetShaderVS2013BUGWORKAROUND)(patched_shader, class_instances, num_instances);
	if (orig_shader)
		orig_shader->Release();
	for (i = 0; i < num_instances; i++) {
		if (class_instances[i])
			class_instances[i]->Release();
	}
	return;

out_drop:
	LeaveCriticalSection(&G->mCriticalSection);
}

void HackerContext::DeferredShaderReplacementBeforeDraw()
{
	Profiling::State profiling_state;

	if (shader_regex_groups.empty())
		return;

	if (Profiling::mode == Profiling::Mode::SUMMARY)
		Profiling::start(&profiling_state);

	if (mCurrentVertexShaderHandle) {
		DeferredShaderReplacement<ID3D11VertexShader,
			&ID3D11DeviceContext::VSGetShader,
			&ID3D11DeviceContext::VSSetShader,
			&ID3D11Device::CreateVertexShader>
			(mCurrentVertexShaderHandle, mCurrentVertexShader, L"vs");
	}
	if (mCurrentHullShaderHandle) {
		DeferredShaderReplacement<ID3D11HullShader,
			&ID3D11DeviceContext::HSGetShader,
			&ID3D11DeviceContext::HSSetShader,
			&ID3D11Device::CreateHullShader>
			(mCurrentHullShaderHandle, mCurrentHullShader, L"hs");
	}
	if (mCurrentDomainShaderHandle) {
		DeferredShaderReplacement<ID3D11DomainShader,
			&ID3D11DeviceContext::DSGetShader,
			&ID3D11DeviceContext::DSSetShader,
			&ID3D11Device::CreateDomainShader>
			(mCurrentDomainShaderHandle, mCurrentDomainShader, L"ds");
	}
	if (mCurrentGeometryShaderHandle) {
		DeferredShaderReplacement<ID3D11GeometryShader,
			&ID3D11DeviceContext::GSGetShader,
			&ID3D11DeviceContext::GSSetShader,
			&ID3D11Device::CreateGeometryShader>
			(mCurrentGeometryShaderHandle, mCurrentGeometryShader, L"gs");
	}
	if (mCurrentPixelShaderHandle) {
		DeferredShaderReplacement<ID3D11PixelShader,
			&ID3D11DeviceContext::PSGetShader,
			&ID3D11DeviceContext::PSSetShader,
			&ID3D11Device::CreatePixelShader>
			(mCurrentPixelShaderHandle, mCurrentPixelShader, L"ps");
	}

	if (Profiling::mode == Profiling::Mode::SUMMARY)
		Profiling::end(&profiling_state, &Profiling::shaderregex_overhead);
}

void HackerContext::DeferredShaderReplacementBeforeDispatch()
{
	if (shader_regex_groups.empty())
		return;

	if (!mCurrentComputeShaderHandle)
		return;

	DeferredShaderReplacement<ID3D11ComputeShader,
		&ID3D11DeviceContext::CSGetShader,
		&ID3D11DeviceContext::CSSetShader,
		&ID3D11Device::CreateComputeShader>
		(mCurrentComputeShaderHandle, mCurrentComputeShader, L"cs");
}

void HackerContext::RunCommandListWithIBThis(CommandList *command_list, DrawCallInfo *call_info, bool post)
{
	ResourceCopyTarget ib_target;

	ib_target.type = ResourceCopyTargetType::INDEX_BUFFER;
	RunCommandListWithThisTarget(mHackerDevice, this, command_list, call_info, &ib_target, post);
}

void FastTextureMatchOperation::run(CommandListState *state)
{
	if (!state->mHackerContext)
		return;

	state->mHackerContext->ApplyFastTextureMatchCommand(stage, kind, hash, &operation, state, ini_line.c_str());
}

void CollectorFinalizeOperation::run(CommandListState *state)
{
	bool ok;

	if (!state->mHackerContext)
		return;

	state->mHackerContext->FrameAnalysisLog("3DMigoto%*s %S\n",
			state->recursion + state->extra_indent, "", ini_line.c_str());
	ok = state->mHackerContext->FinalizeCollectorForDraw(collector_section, source_stage,
			source_slot, state, ini_line.c_str());
	state->mHackerContext->FrameAnalysisLog("3DMigoto%*s   collector finalize %S\n",
			state->recursion + state->extra_indent, "", ok ? L"OK" : L"FAILED");
}

void HackerContext::SyncFastTextureTrackedBinding(ResourceCopyTarget *dst, uint32_t logical_hash,
		ID3D11Resource *logical_resource)
{
	FastShaderResourceBinding *srv_binding = NULL;

	switch (dst->type) {
	case ResourceCopyTargetType::VERTEX_BUFFER:
		if (dst->slot >= D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT)
			return;
		mCurrentVertexBuffersBindings[dst->slot].logical_hash = logical_hash;
		mCurrentVertexBuffersBindings[dst->slot].logical_hash_valid = !!logical_hash;
		mCurrentVertexBuffersBindings[dst->slot].logical_resource = logical_resource;
		mCurrentVertexBuffersBindings[dst->slot].logical_resource_valid = !!logical_resource;
		break;
	case ResourceCopyTargetType::SHADER_RESOURCE:
		if (dst->slot >= D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT)
			return;
		switch (dst->shader_type) {
		case L'v':
			srv_binding = &mFastCurrentVSSRV[dst->slot];
			break;
		case L'p':
			srv_binding = &mFastCurrentPSSRV[dst->slot];
			break;
		case L'c':
			srv_binding = &mCollectorCurrentCSSRV[dst->slot];
			break;
		default:
			break;
		}
		if (srv_binding) {
			srv_binding->logical_hash = logical_hash;
			srv_binding->logical_hash_valid = !!logical_hash;
			srv_binding->logical_resource = logical_resource;
			srv_binding->logical_resource_valid = !!logical_resource;
		}
		break;
	default:
		break;
	}
}

void HackerContext::SyncFastTextureSetResource(ResourceCopyTarget *dst, ID3D11Resource *res,
		ID3D11View *view, UINT stride, UINT offset, DXGI_FORMAT format)
{
	FastShaderResourceBinding *srv_binding = NULL;

	if (!dst)
		return;

	switch (dst->type) {
	case ResourceCopyTargetType::INDEX_BUFFER:
		mCurrentIndexBufferBinding.buffer = (ID3D11Buffer*)res;
		mCurrentIndexBufferBinding.format = format;
		mCurrentIndexBufferBinding.offset = offset;
		mCurrentIndexBufferBinding.is_explicit = true;
		break;
	case ResourceCopyTargetType::VERTEX_BUFFER:
		if (dst->slot >= D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT)
			return;
		mCurrentVertexBuffersBindings[dst->slot].buffer = (ID3D11Buffer*)res;
		mCurrentVertexBuffersBindings[dst->slot].stride = stride;
		mCurrentVertexBuffersBindings[dst->slot].offset = offset;
		mCurrentVertexBuffersBindings[dst->slot].hash = 0;
		mCurrentVertexBuffersBindings[dst->slot].hash_valid = false;
		mCurrentVertexBuffersBindings[dst->slot].logical_hash = 0;
		mCurrentVertexBuffersBindings[dst->slot].logical_hash_valid = false;
		mCurrentVertexBuffersBindings[dst->slot].logical_resource = NULL;
		mCurrentVertexBuffersBindings[dst->slot].logical_resource_valid = false;
		break;
	case ResourceCopyTargetType::SHADER_RESOURCE:
		if (dst->slot >= D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT)
			return;
		switch (dst->shader_type) {
		case L'v':
			srv_binding = &mFastCurrentVSSRV[dst->slot];
			break;
		case L'p':
			srv_binding = &mFastCurrentPSSRV[dst->slot];
			break;
		case L'c':
			srv_binding = &mCollectorCurrentCSSRV[dst->slot];
			break;
		default:
			return;
		}
		srv_binding->view = (ID3D11ShaderResourceView*)view;
		srv_binding->resource = res;
		srv_binding->hash = 0;
		srv_binding->known = true;
		srv_binding->hash_valid = false;
		srv_binding->logical_hash = 0;
		srv_binding->logical_hash_valid = false;
		srv_binding->logical_resource = NULL;
		srv_binding->logical_resource_valid = false;
		break;
	case ResourceCopyTargetType::UNORDERED_ACCESS_VIEW:
		if (dst->shader_type != L'c' || dst->slot >= D3D11_PS_CS_UAV_REGISTER_COUNT)
			return;
		mCollectorCurrentCSUAV[dst->slot].view = (ID3D11UnorderedAccessView*)view;
		mCollectorCurrentCSUAV[dst->slot].resource = res;
		mCollectorCurrentCSUAV[dst->slot].hash = 0;
		mCollectorCurrentCSUAV[dst->slot].known = true;
		mCollectorCurrentCSUAV[dst->slot].hash_valid = false;
		break;
	case ResourceCopyTargetType::CONSTANT_BUFFER:
		if (dst->shader_type != L'c' || dst->slot >= D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT)
			return;
		mCollectorCurrentCSCB[dst->slot].buffer = (ID3D11Buffer*)res;
		mCollectorCurrentCSCB[dst->slot].known = true;
		break;
	default:
		break;
	}
}

void HackerContext::RunFastTextureResourceCopy(ResourceCopyOperation *operation, ResourceCopyTarget *dst,
		CommandListState *state, uint32_t logical_hash, ID3D11Resource *logical_resource)
{
	BackupFastTextureTouchedTarget(dst);

	operation->dst = *dst;
	operation->run(state);
	SyncFastTextureTrackedBinding(dst, logical_hash, logical_resource);
}

void HackerContext::BackupFastTextureTouchedTarget(ResourceCopyTarget *dst)
{
	if (!dst)
		return;

	switch (dst->type) {
	case ResourceCopyTargetType::VERTEX_BUFFER:
		BackupFastTextureTouchedSlot(L'b', dst->slot);
		break;
	case ResourceCopyTargetType::INDEX_BUFFER:
		BackupFastTextureTouchedSlot(L'i', 0);
		break;
	case ResourceCopyTargetType::SHADER_RESOURCE:
		if (dst->shader_type == L'v' || dst->shader_type == L'p' || dst->shader_type == L'c')
			BackupFastTextureTouchedSlot(dst->shader_type, dst->slot);
		break;
	case ResourceCopyTargetType::UNORDERED_ACCESS_VIEW:
		if (dst->shader_type == L'c')
			BackupFastTextureTouchedSlot(L'u', dst->slot);
		break;
	case ResourceCopyTargetType::CONSTANT_BUFFER:
		if (dst->shader_type == L'c')
			BackupFastTextureTouchedSlot(L'C', dst->slot);
		break;
	default:
		break;
	}
}

void HackerContext::BackupFastTextureTouchedSlot(wchar_t stage, UINT slot)
{
	if (!mFastTextureRestoreContext || !mFastTextureRestoreContext->AllowsStage(stage))
		return;

	if (stage == L'i') {
		FastTextureIBRestoreSlot &backup = mFastTextureRestoreContext->fast_texture_ib_restore;

		if (backup.valid)
			return;

		backup.valid = true;
		backup.buffer = mCurrentIndexBufferBinding.buffer;
		if (backup.buffer)
			backup.buffer->AddRef();
		backup.format = mCurrentIndexBufferBinding.format;
		backup.offset = mCurrentIndexBufferBinding.offset;
		backup.is_explicit = mCurrentIndexBufferBinding.is_explicit;
		mFastTextureRestoreContext->fast_texture_restore_touched = true;
		return;
	}

	if (stage == L'b') {
		if (slot >= D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT)
			return;

		FastTextureVBRestoreSlot &backup = mFastTextureRestoreContext->fast_texture_vb_restore[slot];
		VertexBufferBinding &binding = mCurrentVertexBuffersBindings[slot];

		if (backup.valid)
			return;

		backup.valid = true;
		backup.buffer = binding.buffer;
		if (backup.buffer)
			backup.buffer->AddRef();
		backup.stride = binding.stride;
		backup.offset = binding.offset;
		backup.hash = binding.hash;
		backup.hash_valid = binding.hash_valid;
		backup.logical_hash = binding.logical_hash;
		backup.logical_hash_valid = binding.logical_hash_valid;
		backup.logical_resource = binding.logical_resource;
		backup.logical_resource_valid = binding.logical_resource_valid;
		mFastTextureRestoreContext->fast_texture_restore_touched = true;
		return;
	}

	if (stage == L'v' || stage == L'p' || stage == L'c') {
		if (slot >= D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT)
			return;

		FastTextureSRVRestoreSlot &backup = (stage == L'v') ?
			mFastTextureRestoreContext->fast_texture_vs_restore[slot] :
			(stage == L'p') ?
			mFastTextureRestoreContext->fast_texture_ps_restore[slot] :
			mFastTextureRestoreContext->fast_texture_cs_restore[slot];
		FastShaderResourceBinding &binding = (stage == L'v') ?
			mFastCurrentVSSRV[slot] :
			(stage == L'p') ? mFastCurrentPSSRV[slot] :
			mCollectorCurrentCSSRV[slot];
		ID3D11ShaderResourceView *view = NULL;
		ID3D11Resource *resource = NULL;

		if (backup.valid)
			return;

		if (!binding.known) {
			if (stage != L'c')
				return;
			mOrigContext1->CSGetShaderResources(slot, 1, &view);
			if (view) {
				view->GetResource(&resource);
				if (resource)
					resource->Release();
			}
		} else {
			view = binding.view;
			resource = binding.resource;
			if (view)
				view->AddRef();
		}

		backup.valid = true;
		backup.view = view;
		backup.resource = resource;
		backup.hash = binding.known ? binding.hash : 0;
		backup.hash_valid = binding.known ? binding.hash_valid : false;
		backup.logical_hash = binding.known ? binding.logical_hash : 0;
		backup.logical_hash_valid = binding.known ? binding.logical_hash_valid : false;
		backup.logical_resource = binding.known ? binding.logical_resource : NULL;
		backup.logical_resource_valid = binding.known ? binding.logical_resource_valid : false;
		mFastTextureRestoreContext->fast_texture_restore_touched = true;
		return;
	}

	if (stage == L'u') {
		if (slot >= D3D11_PS_CS_UAV_REGISTER_COUNT)
			return;

		FastTextureUAVRestoreSlot &backup = mFastTextureRestoreContext->fast_texture_cs_uav_restore[slot];
		FastUnorderedAccessBinding &binding = mCollectorCurrentCSUAV[slot];

		if (backup.valid)
			return;

		backup.valid = true;
		if (!binding.known) {
			mOrigContext1->CSGetUnorderedAccessViews(slot, 1, &backup.view);
			if (backup.view) {
				backup.view->GetResource(&backup.resource);
				if (backup.resource)
					backup.resource->Release();
			}
		} else {
			backup.view = binding.view;
			backup.resource = binding.resource;
			if (backup.view)
				backup.view->AddRef();
		}
		backup.hash = binding.known ? binding.hash : 0;
		backup.hash_valid = binding.known ? binding.hash_valid : false;
		mFastTextureRestoreContext->fast_texture_restore_touched = true;
		return;
	}

	if (stage == L'C') {
		if (slot >= D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT)
			return;

		FastTextureCBRestoreSlot &backup = mFastTextureRestoreContext->fast_texture_cs_cb_restore[slot];
		FastConstantBufferBinding &binding = mCollectorCurrentCSCB[slot];

		if (backup.valid)
			return;

		backup.valid = true;
		if (!binding.known)
			mOrigContext1->CSGetConstantBuffers(slot, 1, &backup.buffer);
		else {
			backup.buffer = binding.buffer;
			if (backup.buffer)
				backup.buffer->AddRef();
		}
		mFastTextureRestoreContext->fast_texture_restore_touched = true;
	}
}

void HackerContext::RestoreFastTextureTouchedSlots(FastTextureRestoreContext &data)
{
	if (!data.fast_texture_restore_touched)
		return;

	if (data.fast_texture_ib_restore.valid) {
		ID3D11Buffer *buffer = data.fast_texture_ib_restore.buffer;

		mOrigContext1->IASetIndexBuffer(buffer,
				data.fast_texture_ib_restore.format,
				data.fast_texture_ib_restore.offset);
		mCurrentIndexBufferBinding.buffer = buffer;
		mCurrentIndexBufferBinding.format = data.fast_texture_ib_restore.format;
		mCurrentIndexBufferBinding.offset = data.fast_texture_ib_restore.offset;
		mCurrentIndexBufferBinding.is_explicit = data.fast_texture_ib_restore.is_explicit;
	}

	for (UINT slot = 0; slot < D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT; slot++) {
		FastTextureVBRestoreSlot &backup = data.fast_texture_vb_restore[slot];
		ID3D11Buffer *buffer;

		if (!backup.valid)
			continue;

		buffer = backup.buffer;
		mOrigContext1->IASetVertexBuffers(slot, 1, &buffer, &backup.stride, &backup.offset);
		mCurrentVertexBuffersBindings[slot].buffer = buffer;
		mCurrentVertexBuffersBindings[slot].stride = backup.stride;
		mCurrentVertexBuffersBindings[slot].offset = backup.offset;
		mCurrentVertexBuffersBindings[slot].hash = backup.hash;
		mCurrentVertexBuffersBindings[slot].hash_valid = backup.hash_valid;
		mCurrentVertexBuffersBindings[slot].logical_hash = backup.logical_hash;
		mCurrentVertexBuffersBindings[slot].logical_hash_valid = backup.logical_hash_valid;
		mCurrentVertexBuffersBindings[slot].logical_resource = backup.logical_resource;
		mCurrentVertexBuffersBindings[slot].logical_resource_valid = backup.logical_resource_valid;
	}

	for (UINT slot = 0; slot < D3D11_PS_CS_UAV_REGISTER_COUNT; slot++) {
		FastTextureUAVRestoreSlot &backup = data.fast_texture_cs_uav_restore[slot];
		ID3D11UnorderedAccessView *view;
		UINT initial_count = (UINT)-1;

		if (!backup.valid)
			continue;

		view = backup.view;
		mOrigContext1->CSSetUnorderedAccessViews(slot, 1, &view, &initial_count);
		mCollectorCurrentCSUAV[slot].view = view;
		mCollectorCurrentCSUAV[slot].resource = backup.resource;
		mCollectorCurrentCSUAV[slot].hash = backup.hash;
		mCollectorCurrentCSUAV[slot].known = true;
		mCollectorCurrentCSUAV[slot].hash_valid = backup.hash_valid;
	}

	for (UINT slot = 0; slot < D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT; slot++) {
		FastTextureSRVRestoreSlot &vs_backup = data.fast_texture_vs_restore[slot];
		FastTextureSRVRestoreSlot &ps_backup = data.fast_texture_ps_restore[slot];
		FastTextureSRVRestoreSlot &cs_backup = data.fast_texture_cs_restore[slot];
		ID3D11ShaderResourceView *view;

		if (vs_backup.valid) {
			view = vs_backup.view;
			mOrigContext1->VSSetShaderResources(slot, 1, &view);
			mFastCurrentVSSRV[slot].view = view;
			mFastCurrentVSSRV[slot].resource = vs_backup.resource;
			mFastCurrentVSSRV[slot].hash = vs_backup.hash;
			mFastCurrentVSSRV[slot].known = true;
			mFastCurrentVSSRV[slot].hash_valid = vs_backup.hash_valid;
			mFastCurrentVSSRV[slot].logical_hash = vs_backup.logical_hash;
			mFastCurrentVSSRV[slot].logical_hash_valid = vs_backup.logical_hash_valid;
			mFastCurrentVSSRV[slot].logical_resource = vs_backup.logical_resource;
			mFastCurrentVSSRV[slot].logical_resource_valid = vs_backup.logical_resource_valid;
		}

		if (ps_backup.valid) {
			view = ps_backup.view;
			mOrigContext1->PSSetShaderResources(slot, 1, &view);
			mFastCurrentPSSRV[slot].view = view;
			mFastCurrentPSSRV[slot].resource = ps_backup.resource;
			mFastCurrentPSSRV[slot].hash = ps_backup.hash;
			mFastCurrentPSSRV[slot].known = true;
			mFastCurrentPSSRV[slot].hash_valid = ps_backup.hash_valid;
			mFastCurrentPSSRV[slot].logical_hash = ps_backup.logical_hash;
			mFastCurrentPSSRV[slot].logical_hash_valid = ps_backup.logical_hash_valid;
			mFastCurrentPSSRV[slot].logical_resource = ps_backup.logical_resource;
			mFastCurrentPSSRV[slot].logical_resource_valid = ps_backup.logical_resource_valid;
		}

		if (cs_backup.valid) {
			view = cs_backup.view;
			mOrigContext1->CSSetShaderResources(slot, 1, &view);
			mCollectorCurrentCSSRV[slot].view = view;
			mCollectorCurrentCSSRV[slot].resource = cs_backup.resource;
			mCollectorCurrentCSSRV[slot].hash = cs_backup.hash;
			mCollectorCurrentCSSRV[slot].known = true;
			mCollectorCurrentCSSRV[slot].hash_valid = cs_backup.hash_valid;
			mCollectorCurrentCSSRV[slot].logical_hash = cs_backup.logical_hash;
			mCollectorCurrentCSSRV[slot].logical_hash_valid = cs_backup.logical_hash_valid;
			mCollectorCurrentCSSRV[slot].logical_resource = cs_backup.logical_resource;
			mCollectorCurrentCSSRV[slot].logical_resource_valid = cs_backup.logical_resource_valid;
		}
	}

	for (UINT slot = 0; slot < D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT; slot++) {
		FastTextureCBRestoreSlot &backup = data.fast_texture_cs_cb_restore[slot];
		ID3D11Buffer *buffer;

		if (!backup.valid)
			continue;

		buffer = backup.buffer;
		mOrigContext1->CSSetConstantBuffers(slot, 1, &buffer);
		mCollectorCurrentCSCB[slot].buffer = buffer;
		mCollectorCurrentCSCB[slot].known = true;
	}

	data.ClearFastTextureRestoreSlots();
}

bool HackerContext::GetFastVertexBufferHash(VertexBufferBinding *binding, uint32_t *hash)
{
	if (!binding->buffer)
		return false;

	if (!binding->hash_valid) {
		EnterCriticalSectionPretty(&G->mCriticalSection);
			binding->hash = GetResourceHash(binding->buffer);
		LeaveCriticalSection(&G->mCriticalSection);
		binding->hash_valid = true;
	}

	*hash = binding->hash;
	return !!*hash;
}

bool HackerContext::GetFastShaderResourceHash(FastShaderResourceBinding *binding, uint32_t *hash)
{
	if (!binding->view)
		return false;

	if (!binding->resource) {
		binding->view->GetResource(&binding->resource);
		if (!binding->resource)
			return false;
		binding->resource->Release();
	}

	if (!binding->hash_valid) {
		EnterCriticalSectionPretty(&G->mCriticalSection);
			binding->hash = GetResourceHash(binding->resource);
		LeaveCriticalSection(&G->mCriticalSection);
		binding->hash_valid = true;
	}

	*hash = binding->hash;
	return !!*hash;
}

bool HackerContext::GetFastVertexBufferLogicalHash(VertexBufferBinding *binding, uint32_t *hash)
{
	if (binding->logical_hash_valid) {
		*hash = binding->logical_hash;
		return !!*hash;
	}

	if (!GetFastVertexBufferHash(binding, hash))
		return false;

	binding->logical_hash = *hash;
	binding->logical_hash_valid = true;
	return !!*hash;
}

bool HackerContext::GetFastShaderResourceLogicalHash(FastShaderResourceBinding *binding, uint32_t *hash)
{
	if (binding->logical_hash_valid) {
		*hash = binding->logical_hash;
		return !!*hash;
	}

	if (!GetFastShaderResourceHash(binding, hash))
		return false;

	binding->logical_hash = *hash;
	binding->logical_hash_valid = true;
	return !!*hash;
}

CustomResource *HackerContext::ResolveActiveCustomResource(CustomResource *resource)
{
	CustomResource *instance;

	if (!resource || !mFastDynamicResourceSlotActive || resource->dynamic_slots <= 0)
		return resource;

	instance = resource->GetDynamicInstance(mFastDynamicResourceSlot);
	return instance ? instance : resource;
}

void HackerContext::PushFastDynamicResourceSlot(UINT slot, bool *old_active, UINT *old_slot)
{
	if (old_active)
		*old_active = mFastDynamicResourceSlotActive;
	if (old_slot)
		*old_slot = mFastDynamicResourceSlot;
	mFastDynamicResourceSlotActive = true;
	mFastDynamicResourceSlot = slot;
}

void HackerContext::PopFastDynamicResourceSlot(bool old_active, UINT old_slot)
{
	mFastDynamicResourceSlotActive = old_active;
	mFastDynamicResourceSlot = old_slot;
}

void HackerContext::ClearFastDynamicResourceMappings()
{
	for (auto &source_it : mFastDynamicResourceMappings) {
		if (source_it.first)
			source_it.first->Release();
	}
	mFastDynamicResourceMappings.clear();
}

static const unsigned FAST_DYNAMIC_RESOURCE_MAPPING_TTL_FRAMES = 120;

void HackerContext::ResetFastDynamicResourceMappingsForFrame()
{
	unsigned frame_no = G->frame_no ? G->frame_no : 1;

	if (mFastDynamicResourceMappingFrameNo == G->frame_no)
		return;

	for (auto source_it = mFastDynamicResourceMappings.begin();
			source_it != mFastDynamicResourceMappings.end();) {
		FastDynamicResourceTargets &targets = source_it->second;

		for (auto target_it = targets.begin(); target_it != targets.end();) {
			unsigned last_seen_frame = target_it->second.last_seen_frame;

			if (!last_seen_frame || frame_no < last_seen_frame ||
					frame_no - last_seen_frame > FAST_DYNAMIC_RESOURCE_MAPPING_TTL_FRAMES)
				target_it = targets.erase(target_it);
			else
				++target_it;
		}

		if (targets.empty()) {
			if (source_it->first)
				source_it->first->Release();
			source_it = mFastDynamicResourceMappings.erase(source_it);
		} else {
			++source_it;
		}
	}

	for (UINT i = 0; i < D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT; i++) {
		mCurrentVertexBuffersBindings[i].logical_resource = NULL;
		mCurrentVertexBuffersBindings[i].logical_resource_valid = false;
	}
	for (UINT i = 0; i < D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT; i++) {
		mFastCurrentVSSRV[i].logical_resource = NULL;
		mFastCurrentVSSRV[i].logical_resource_valid = false;
		mFastCurrentPSSRV[i].logical_resource = NULL;
		mFastCurrentPSSRV[i].logical_resource_valid = false;
	}
	mFastDynamicResourceMappingFrameNo = G->frame_no;
}

void HackerContext::AddFastDynamicResourceMapping(ID3D11Resource *source, CustomResource *resource,
		UINT current_slot, UINT prev_slot, bool has_prev)
{
	decltype(mFastDynamicResourceMappings)::iterator source_it;

	if (!source || !resource)
		return;
	if (resource->dynamic_slots <= 0 || current_slot >= (UINT)resource->dynamic_slots)
		return;
	if (prev_slot >= (UINT)resource->dynamic_slots)
		prev_slot = current_slot;

	ResetFastDynamicResourceMappingsForFrame();
	source_it = mFastDynamicResourceMappings.find(source);
	if (source_it == mFastDynamicResourceMappings.end()) {
		source->AddRef();
		source_it = mFastDynamicResourceMappings.emplace(source, FastDynamicResourceTargets()).first;
	}
	source_it->second[resource] = FastDynamicResourceTarget(current_slot, prev_slot,
			G->frame_no ? G->frame_no : 1, has_prev);
}

bool HackerContext::FindFastDynamicResourceMapping(ID3D11Resource *source, CustomResource *resource,
		UINT *current_slot, UINT *prev_slot, bool *has_prev, unsigned *last_seen_frame)
{
	auto source_it = mFastDynamicResourceMappings.find(source);
	FastDynamicResourceTargets::iterator target_it;

	if (current_slot)
		*current_slot = 0;
	if (prev_slot)
		*prev_slot = 0;
	if (has_prev)
		*has_prev = false;
	if (last_seen_frame)
		*last_seen_frame = 0;
	if (!source || !resource)
		return false;

	ResetFastDynamicResourceMappingsForFrame();
	source_it = mFastDynamicResourceMappings.find(source);
	if (source_it == mFastDynamicResourceMappings.end())
		return false;
	target_it = source_it->second.find(resource);
	if (target_it == source_it->second.end())
		return false;
	if (current_slot)
		*current_slot = target_it->second.current_slot;
	if (prev_slot)
		*prev_slot = target_it->second.prev_slot;
	if (has_prev)
		*has_prev = target_it->second.has_prev;
	if (last_seen_frame)
		*last_seen_frame = target_it->second.last_seen_frame;
	return true;
}

bool HackerContext::ResolveFastTextureSlotResource(wchar_t stage, UINT slot, ID3D11Resource **resource)
{
	FastShaderResourceBinding *srv_binding = NULL;

	if (resource)
		*resource = NULL;

	if (stage == L'b') {
		if (slot >= D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT ||
				!mCurrentVertexBuffersBindings[slot].buffer)
			return false;
		if (resource)
			*resource = mCurrentVertexBuffersBindings[slot].logical_resource_valid ?
				mCurrentVertexBuffersBindings[slot].logical_resource :
				mCurrentVertexBuffersBindings[slot].buffer;
		return true;
	}

	if (slot >= D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT)
		return false;
	if (stage == L'v')
		srv_binding = &mFastCurrentVSSRV[slot];
	else if (stage == L'p')
		srv_binding = &mFastCurrentPSSRV[slot];
	else
		return false;

	if (srv_binding->logical_resource_valid) {
		if (resource)
			*resource = srv_binding->logical_resource;
		return true;
	}

	if (!srv_binding->view)
		return false;
	if (!srv_binding->resource) {
		srv_binding->view->GetResource(&srv_binding->resource);
		if (!srv_binding->resource)
			return false;
		srv_binding->resource->Release();
	}
	if (resource)
		*resource = srv_binding->resource;
	return true;
}

void HackerContext::ApplyFastTextureMatchCommand(wchar_t stage, FastTextureMatchOperation::MatchKind kind,
		uint32_t match_hash,
		ResourceCopyOperation *operation, CommandListState *state, const wchar_t *ini_line)
{
	ResourceCopyTarget dst;
	std::vector<UINT> *slots = NULL;
	CommandListState::FastTextureMatchSlotSnapshot *snapshot = NULL;
	uint32_t hash;
	UINT dynamic_slot = 0;
	UINT dynamic_prev_slot = 0;
	unsigned dynamic_last_seen_frame = 0;
	bool dynamic_has_prev = false;
	ID3D11Resource *slot_resource = NULL;

	switch (stage) {
	case L'b':
		slots = &G->mFastTextureMatchVBSlots;
		snapshot = state->fast_match_vb_snapshot;
		break;
	case L'v':
		slots = &G->mFastTextureMatchVSSlots;
		snapshot = state->fast_match_vs_snapshot;
		break;
	case L'p':
		slots = &G->mFastTextureMatchPSSlots;
		snapshot = state->fast_match_ps_snapshot;
		break;
	default:
		return;
	}

	if (G->analyse_frame && kind == FastTextureMatchOperation::MatchKind::DYNAMIC_PREV) {
		if (stage == L'b') {
			FrameAnalysisLog("3DMigoto FastTextureOverride dynamic_prev ignored for vb stage\n");
			return;
		}
		if (!operation->src.custom_resource) {
			FrameAnalysisLog("3DMigoto FastTextureOverride dynamic_prev skipped: no target resource\n");
			return;
		}
		if (!state->fast_dynamic_vb_valid) {
			FrameAnalysisLog("3DMigoto FastTextureOverride dynamic_prev skipped: no prior vb dynamic match\n");
			return;
		}
		FrameAnalysisLog("3DMigoto FastTextureOverride dynamic_prev scan vb%u dyn_slot=%u prev_slot=%u hash=%08x vb=0x%p stage=%lc\n",
				state->fast_dynamic_vb_slot, state->fast_dynamic_vb_dynamic_slot,
				state->fast_dynamic_vb_prev_dynamic_slot, state->fast_dynamic_vb_hash,
				state->fast_dynamic_vb_resource, stage);
	}

	if (G->analyse_frame && kind == FastTextureMatchOperation::MatchKind::DYNAMIC &&
			!operation->src.custom_resource) {
		FrameAnalysisLog("3DMigoto FastTextureOverride dynamic skipped: no target resource stage=%lc\n",
				stage);
		return;
	}

	for (UINT slot : *slots) {
		if (kind == FastTextureMatchOperation::MatchKind::DYNAMIC_PREV) {
			if (stage == L'b')
				continue;
			if (!state->fast_dynamic_vb_valid || !operation->src.custom_resource)
				continue;
			if (slot >= D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT)
				continue;
			if (snapshot[slot].valid && !snapshot[slot].hash) {
				if (G->analyse_frame)
					FrameAnalysisLog("3DMigoto FastTextureOverride dynamic_prev skip stage=%lc slot=%u reason=overwritten\n",
							stage, slot);
				continue;
			}
			if (!snapshot[slot].valid) {
				snapshot[slot].hash = 0;
				if (stage == L'v')
					GetFastShaderResourceLogicalHash(&mFastCurrentVSSRV[slot], &snapshot[slot].hash);
				else
					GetFastShaderResourceLogicalHash(&mFastCurrentPSSRV[slot], &snapshot[slot].hash);
				snapshot[slot].valid = true;
			}

			hash = snapshot[slot].hash;
			if (!hash) {
				if (G->analyse_frame)
					FrameAnalysisLog("3DMigoto FastTextureOverride dynamic_prev skip stage=%lc slot=%u reason=no_hash\n",
							stage, slot);
				continue;
			}
			if (hash != state->fast_dynamic_vb_hash) {
				if (G->analyse_frame)
					FrameAnalysisLog("3DMigoto FastTextureOverride dynamic_prev skip stage=%lc slot=%u reason=hash_mismatch hash=%08x vb_hash=%08x\n",
							stage, slot, hash, state->fast_dynamic_vb_hash);
				continue;
			}
			if (!ResolveFastTextureSlotResource(stage, slot, &slot_resource)) {
				if (G->analyse_frame)
					FrameAnalysisLog("3DMigoto FastTextureOverride dynamic_prev skip stage=%lc slot=%u reason=no_resource hash=%08x\n",
							stage, slot, hash);
				continue;
			}
			if (slot_resource == state->fast_dynamic_vb_resource) {
				if (G->analyse_frame)
					FrameAnalysisLog("3DMigoto FastTextureOverride dynamic_prev skip stage=%lc slot=%u reason=same_as_vb source=0x%p\n",
							stage, slot, slot_resource);
				continue;
			}

			dst = ResourceCopyTarget();
			dst.type = ResourceCopyTargetType::SHADER_RESOURCE;
			dst.shader_type = stage;
			dst.slot = slot;

			CustomResource *prev_resource = operation->src.custom_resource;
			CustomResource *current_resource = prev_resource ? prev_resource->dynamic_prev_of : NULL;
			ResourceCopyOperation prev_operation;
			bool old_active;
			UINT old_slot;
			UINT mapped_prev_slot = 0;
			UINT ignored_prev_slot = 0;
			bool ignored_has_prev = false;
			bool mapped_prev = false;

			if (!current_resource)
				continue;

			mapped_prev = FindFastDynamicResourceMapping(slot_resource, current_resource,
					&mapped_prev_slot, &ignored_prev_slot, &ignored_has_prev);
			if (!mapped_prev)
				mapped_prev_slot = state->fast_dynamic_vb_dynamic_slot;

			prev_operation.src = operation->src;
			prev_operation.src.custom_resource = current_resource;
			prev_operation.options = operation->options;
			prev_operation.ini_line = operation->ini_line;
			PushFastDynamicResourceSlot(mapped_prev_slot, &old_active, &old_slot);
			RunFastTextureResourceCopy(&prev_operation, &dst, state, hash, slot_resource);
			PopFastDynamicResourceSlot(old_active, old_slot);

			snapshot[slot].valid = true;
			snapshot[slot].hash = 0;

			if (G->analyse_frame)
				FrameAnalysisLog("3DMigoto FastTextureOverride match dynamic_prev stage=%lc slot=%u prev_slot=%u mapped=%u hash=%08x source=0x%p vb=0x%p\n",
						stage, slot, mapped_prev_slot, mapped_prev ? 1 : 0,
						hash, slot_resource, state->fast_dynamic_vb_resource);
			continue;
		}

		if (kind == FastTextureMatchOperation::MatchKind::DYNAMIC) {
			if (slot >= (UINT)(stage == L'b' ? D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT :
						D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT))
				continue;
			if (snapshot[slot].valid && !snapshot[slot].hash) {
				if (G->analyse_frame && operation->src.custom_resource) {
					if (stage == L'b')
						FrameAnalysisLog("3DMigoto FastTextureOverride dynamic skip stage=vb slot=%u reason=overwritten\n",
								slot);
					else
						FrameAnalysisLog("3DMigoto FastTextureOverride dynamic skip stage=%lc slot=%u reason=overwritten\n",
								stage, slot);
				}
				continue;
			}
			if (!operation->src.custom_resource)
				continue;
			if (!ResolveFastTextureSlotResource(stage, slot, &slot_resource)) {
				if (G->analyse_frame) {
					if (stage == L'b')
						FrameAnalysisLog("3DMigoto FastTextureOverride dynamic skip stage=vb slot=%u reason=no_source\n",
								slot);
					else
						FrameAnalysisLog("3DMigoto FastTextureOverride dynamic skip stage=%lc slot=%u reason=no_source\n",
								stage, slot);
				}
				continue;
			}
			dynamic_prev_slot = 0;
			dynamic_last_seen_frame = 0;
			dynamic_has_prev = false;
			if (!FindFastDynamicResourceMapping(slot_resource, operation->src.custom_resource,
						&dynamic_slot, &dynamic_prev_slot, &dynamic_has_prev,
						&dynamic_last_seen_frame)) {
				if (G->analyse_frame) {
					if (stage == L'b')
						FrameAnalysisLog("3DMigoto FastTextureOverride dynamic skip stage=vb slot=%u reason=no_mapping source=0x%p\n",
								slot, slot_resource);
					else
						FrameAnalysisLog("3DMigoto FastTextureOverride dynamic skip stage=%lc slot=%u reason=no_mapping source=0x%p\n",
								stage, slot, slot_resource);
				}
				continue;
			}
			if (dynamic_last_seen_frame != (G->frame_no ? G->frame_no : 1)) {
				if (G->analyse_frame) {
					if (stage == L'b')
						FrameAnalysisLog("3DMigoto FastTextureOverride dynamic skip stage=vb slot=%u reason=stale_mapping source=0x%p last_seen=%u frame=%u\n",
								slot, slot_resource, dynamic_last_seen_frame, G->frame_no ? G->frame_no : 1);
					else
						FrameAnalysisLog("3DMigoto FastTextureOverride dynamic skip stage=%lc slot=%u reason=stale_mapping source=0x%p last_seen=%u frame=%u\n",
								stage, slot, slot_resource, dynamic_last_seen_frame, G->frame_no ? G->frame_no : 1);
				}
				continue;
			}
			if (!dynamic_has_prev)
				dynamic_prev_slot = dynamic_slot;
			if (stage == L'b') {
				hash = 0;
				GetFastVertexBufferLogicalHash(&mCurrentVertexBuffersBindings[slot], &hash);
				state->fast_dynamic_vb_valid = !!hash;
				state->fast_dynamic_vb_slot = slot;
				state->fast_dynamic_vb_dynamic_slot = dynamic_slot;
				state->fast_dynamic_vb_prev_dynamic_slot = dynamic_prev_slot;
				state->fast_dynamic_vb_hash = hash;
				state->fast_dynamic_vb_resource = slot_resource;
			}

			dst = ResourceCopyTarget();
			if (stage == L'b') {
				dst.type = ResourceCopyTargetType::VERTEX_BUFFER;
			} else {
				dst.type = ResourceCopyTargetType::SHADER_RESOURCE;
				dst.shader_type = stage;
			}
			dst.slot = slot;

			bool old_active;
			UINT old_slot;
			PushFastDynamicResourceSlot(dynamic_slot, &old_active, &old_slot);
			RunFastTextureResourceCopy(operation, &dst, state, stage == L'b' ? hash : 0, slot_resource);
			PopFastDynamicResourceSlot(old_active, old_slot);

			snapshot[slot].valid = true;
			snapshot[slot].hash = 0;

			if (G->analyse_frame && operation->src.custom_resource) {
				if (stage == L'b')
					FrameAnalysisLog("3DMigoto FastTextureOverride match dynamic stage=vb slot=%u dyn_slot=%u prev_slot=%u hash=%08x source=0x%p\n",
							slot, dynamic_slot, dynamic_prev_slot, hash, slot_resource);
				else
					FrameAnalysisLog("3DMigoto FastTextureOverride match dynamic stage=%lc slot=%u dyn_slot=%u source=0x%p\n",
							stage, slot, dynamic_slot, slot_resource);
			}
			continue;
		}

		if (stage == L'b') {
			if (slot >= D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT)
				continue;
			if (!snapshot[slot].valid) {
				snapshot[slot].hash = 0;
				GetFastVertexBufferLogicalHash(&mCurrentVertexBuffersBindings[slot], &snapshot[slot].hash);
				snapshot[slot].valid = true;
			}
		} else {
			if (slot >= D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT)
				continue;
			if (!snapshot[slot].valid) {
				snapshot[slot].hash = 0;
				if (stage == L'v')
					GetFastShaderResourceLogicalHash(&mFastCurrentVSSRV[slot], &snapshot[slot].hash);
				else
					GetFastShaderResourceLogicalHash(&mFastCurrentPSSRV[slot], &snapshot[slot].hash);
				snapshot[slot].valid = true;
			}
		}

		hash = snapshot[slot].hash;
		if (!hash || hash != match_hash)
			continue;

		dst = ResourceCopyTarget();
		if (stage == L'b') {
			dst.type = ResourceCopyTargetType::VERTEX_BUFFER;
		} else {
			dst.type = ResourceCopyTargetType::SHADER_RESOURCE;
			dst.shader_type = stage;
		}
		dst.slot = slot;
		RunFastTextureResourceCopy(operation, &dst, state, hash);

		if (G->analyse_frame && operation->src.custom_resource) {
			if (stage == L'b')
				FrameAnalysisLog("3DMigoto FastTextureOverride %S match vb%u hash=%08x -> [%S]\n",
						ini_line, slot, hash, operation->src.custom_resource->name.c_str());
			else
				FrameAnalysisLog("3DMigoto FastTextureOverride %S match %lc%ls%u hash=%08x -> [%S]\n",
						ini_line, stage, L"s-t", slot, hash, operation->src.custom_resource->name.c_str());
		}
	}
}

void HackerContext::TrackFastShaderResources(FastShaderResourceBinding *current_srvs, std::vector<UINT> *tracked_slots,
		UINT StartSlot, UINT NumViews, ID3D11ShaderResourceView *const *ppShaderResourceViews)
{
	if (!tracked_slots)
		return;

	for (UINT slot : *tracked_slots) {
		ID3D11ShaderResourceView *new_view = NULL;
		FastShaderResourceBinding *binding;

		if (slot < StartSlot || slot >= StartSlot + NumViews ||
				slot >= D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT)
			continue;

		if (ppShaderResourceViews)
			new_view = ppShaderResourceViews[slot - StartSlot];

		binding = &current_srvs[slot];
		binding->view = new_view;
		binding->resource = NULL;
		binding->hash = 0;
		binding->known = true;
		binding->hash_valid = false;
		binding->logical_hash = 0;
		binding->logical_hash_valid = false;
		binding->logical_resource = NULL;
		binding->logical_resource_valid = false;
	}
}

void HackerContext::TrackFastShaderResourceRange(FastShaderResourceBinding *current_srvs,
		UINT StartSlot, UINT NumViews, ID3D11ShaderResourceView *const *ppShaderResourceViews)
{
	UINT end = StartSlot + NumViews;

	if (end > D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT)
		end = D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT;

	for (UINT slot = StartSlot; slot < end; slot++) {
		ID3D11ShaderResourceView *new_view = NULL;
		FastShaderResourceBinding *binding = &current_srvs[slot];

		if (ppShaderResourceViews)
			new_view = ppShaderResourceViews[slot - StartSlot];

		binding->view = new_view;
		binding->resource = NULL;
		binding->hash = 0;
		binding->known = true;
		binding->hash_valid = false;
		binding->logical_hash = 0;
		binding->logical_hash_valid = false;
		binding->logical_resource = NULL;
		binding->logical_resource_valid = false;
	}
}

void HackerContext::TrackCollectorCSShaderResources(UINT StartSlot, UINT NumViews, ID3D11ShaderResourceView *const *ppShaderResourceViews)
{
	if (G->mCollectors.empty())
		return;

	for (UINT slot : G->mCollectorCSSRVSlots) {
		if (slot < StartSlot || slot >= StartSlot + NumViews ||
				slot >= D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT)
			continue;
		UINT idx = slot - StartSlot;
		if (ppShaderResourceViews)
			mCollectorCurrentCSSRV[slot].view = ppShaderResourceViews[idx];
		else
			mCollectorCurrentCSSRV[slot].view = NULL;
		mCollectorCurrentCSSRV[slot].resource = NULL;
		mCollectorCurrentCSSRV[slot].hash = 0;
		mCollectorCurrentCSSRV[slot].known = true;
		mCollectorCurrentCSSRV[slot].hash_valid = false;
		mCollectorCurrentCSSRV[slot].logical_hash = 0;
		mCollectorCurrentCSSRV[slot].logical_hash_valid = false;
		mCollectorCurrentCSSRV[slot].logical_resource = NULL;
		mCollectorCurrentCSSRV[slot].logical_resource_valid = false;
	}
}

void HackerContext::TrackCollectorCSUnorderedAccessViews(UINT StartSlot, UINT NumUAVs, ID3D11UnorderedAccessView *const *ppUnorderedAccessViews)
{
	if (G->mCollectors.empty())
		return;

	for (UINT slot : G->mCollectorCSUAVSlots) {
		if (slot < StartSlot || slot >= StartSlot + NumUAVs ||
				slot >= D3D11_PS_CS_UAV_REGISTER_COUNT)
			continue;
		UINT idx = slot - StartSlot;
		if (ppUnorderedAccessViews)
			mCollectorCurrentCSUAV[slot].view = ppUnorderedAccessViews[idx];
		else
			mCollectorCurrentCSUAV[slot].view = NULL;
		mCollectorCurrentCSUAV[slot].resource = NULL;
		mCollectorCurrentCSUAV[slot].hash = 0;
		mCollectorCurrentCSUAV[slot].known = true;
		mCollectorCurrentCSUAV[slot].hash_valid = false;
	}
}

static const unsigned COLLECTOR_CB_WATCH_TTL_FRAMES = 120;

static bool IsCollectorWatchedConstantBuffer(ID3D11Resource *resource, ResourceHandleInfo **out_info = NULL)
{
	ResourceHandleInfo *info = NULL;
	unsigned frame_no = G->frame_no ? G->frame_no : 1;

	if (out_info)
		*out_info = NULL;
	if (G->mCollectors.empty() || !resource)
		return false;

	info = GetResourceHandleInfo(resource);
	if (!info || info->type != D3D11_RESOURCE_DIMENSION_BUFFER)
		return false;
	if (!(info->descBuf.BindFlags & D3D11_BIND_CONSTANT_BUFFER))
		return false;
	if (!info->collector_cb_last_seen_frame ||
			frame_no < info->collector_cb_last_seen_frame ||
			frame_no - info->collector_cb_last_seen_frame > COLLECTOR_CB_WATCH_TTL_FRAMES)
		return false;

	if (out_info)
		*out_info = info;
	return true;
}

static void MarkCollectorConstantBufferWatched(ID3D11Buffer *buffer)
{
	ResourceHandleInfo *info = NULL;

	if (G->mCollectors.empty() || !buffer)
		return;

	info = GetResourceHandleInfo((ID3D11Resource*)buffer);
	if (!info || info->type != D3D11_RESOURCE_DIMENSION_BUFFER ||
			!(info->descBuf.BindFlags & D3D11_BIND_CONSTANT_BUFFER))
		return;

	EnterCriticalSectionPretty(&G->mCriticalSection);
		info->collector_cb_last_seen_frame = G->frame_no ? G->frame_no : 1;
	LeaveCriticalSection(&G->mCriticalSection);
}

void HackerContext::TrackCollectorCSConstantBuffers(UINT StartSlot, UINT NumBuffers, ID3D11Buffer *const *ppConstantBuffers)
{
	if (G->mCollectors.empty())
		return;

	for (UINT slot : G->mCollectorCSCBSlots) {
		if (slot < StartSlot || slot >= StartSlot + NumBuffers ||
				slot >= D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT)
			continue;
		UINT idx = slot - StartSlot;
		if (ppConstantBuffers)
			mCollectorCurrentCSCB[slot].buffer = ppConstantBuffers[idx];
		else
			mCollectorCurrentCSCB[slot].buffer = NULL;
		mCollectorCurrentCSCB[slot].known = true;
		MarkCollectorConstantBufferWatched(mCollectorCurrentCSCB[slot].buffer);
	}
}

bool HackerContext::ResolveCollectorResource(const CollectorCSSlot &slot, ID3D11Resource **resource, uint32_t *hash, bool need_hash)
{
	FastShaderResourceBinding *srv_binding = NULL;
	FastUnorderedAccessBinding *uav_binding = NULL;
	ID3D11Resource *resolved = NULL;
	uint32_t resolved_hash = 0;

	if (resource)
		*resource = NULL;
	if (hash)
		*hash = 0;

	if (slot.type == L't') {
		if (slot.slot >= D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT)
			return false;
		srv_binding = &mCollectorCurrentCSSRV[slot.slot];
		if (!srv_binding->view)
			return false;
		if (!srv_binding->resource) {
			srv_binding->view->GetResource(&srv_binding->resource);
			if (!srv_binding->resource)
				return false;
			srv_binding->resource->Release();
		}
		resolved = srv_binding->resource;
		if (need_hash && !srv_binding->hash_valid) {
			EnterCriticalSectionPretty(&G->mCriticalSection);
				srv_binding->hash = GetResourceHash(resolved);
			LeaveCriticalSection(&G->mCriticalSection);
			srv_binding->hash_valid = true;
		}
		resolved_hash = srv_binding->hash;
	} else if (slot.type == L'u') {
		if (slot.slot >= D3D11_PS_CS_UAV_REGISTER_COUNT)
			return false;
		uav_binding = &mCollectorCurrentCSUAV[slot.slot];
		if (!uav_binding->view)
			return false;
		if (!uav_binding->resource) {
			uav_binding->view->GetResource(&uav_binding->resource);
			if (!uav_binding->resource)
				return false;
			uav_binding->resource->Release();
		}
		resolved = uav_binding->resource;
		if (need_hash && !uav_binding->hash_valid) {
			EnterCriticalSectionPretty(&G->mCriticalSection);
				uav_binding->hash = GetResourceHash(resolved);
			LeaveCriticalSection(&G->mCriticalSection);
			uav_binding->hash_valid = true;
		}
		resolved_hash = uav_binding->hash;
	} else {
		return false;
	}

	if (resource)
		*resource = resolved;
	if (hash)
		*hash = resolved_hash;
	return !!resolved;
}

bool HackerContext::ReadCollectorCBValue(const CollectorCBValue &source, uint32_t *value)
{
	ResourceHandleInfo *info = NULL;
	size_t offset;

	if (value)
		*value = 0;
	if (source.slot >= D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT)
		return false;
	if (!mCollectorCurrentCSCB[source.slot].buffer)
		return false;
	if (!IsCollectorWatchedConstantBuffer(mCollectorCurrentCSCB[source.slot].buffer))
		return false;

	offset = (size_t)source.index * sizeof(uint32_t);

	EnterCriticalSectionPretty(&G->mCriticalSection);
		info = GetResourceHandleInfo(mCollectorCurrentCSCB[source.slot].buffer);
		if (!info || !info->cached_data_valid ||
				offset + sizeof(uint32_t) > info->cached_data_size) {
			LeaveCriticalSection(&G->mCriticalSection);
			return false;
		}
		memcpy(value, info->cached_data.data() + offset, sizeof(uint32_t));
	LeaveCriticalSection(&G->mCriticalSection);

	return true;
}

static void ClearCollectorGroup(CollectorRule *collector, ID3D11Resource *group_resource)
{
	auto group_it = collector->groups.find(group_resource);
	if (group_it == collector->groups.end())
		return;

	CollectorGroup &group = group_it->second;
	for (auto &record_it : group.records) {
		if (record_it.second.source)
			record_it.second.source->Release();
	}
	for (auto &source_it : group.mapping_sources) {
		if (source_it.second)
			source_it.second->Release();
	}
	if (group.group_resource)
		group.group_resource->Release();
	collector->groups.erase(group_it);
}

static void ClearCollectorGroups(CollectorRule *collector)
{
	while (!collector->groups.empty())
		ClearCollectorGroup(collector, collector->groups.begin()->first);
}

static UINT CollectorSlotKey(const CollectorCSSlot &slot)
{
	return ((UINT)slot.type << 16) | slot.slot;
}

void HackerContext::AdvanceCollectorFrame(CollectorRule *collector)
{
	if (!collector)
		return;

	if (collector->frame_no == G->frame_no)
		return;

	ClearCollectorGroups(collector);
	for (auto state_it = collector->dynamic_slot_states.begin();
			state_it != collector->dynamic_slot_states.end();) {
		if (G->frame_no - state_it->second.last_seen_frame > 120)
			state_it = collector->dynamic_slot_states.erase(state_it);
		else
			++state_it;
	}
	collector->frame_no = G->frame_no;
}

void HackerContext::ProcessCollectorsBeforeDispatch(DispatchContext *context)
{
	ID3D11Resource *group_resource = NULL;
	ID3D11Resource *source_resource = NULL;
	ID3D11Resource *mapping_resource = NULL;
	uint32_t hash = 0;
	uint32_t key = 0;
	bool matched, post_matched;

	if (G->mCollectors.empty() || mCollectorPaused ||
			context->call_info.type != DrawCall::Dispatch)
		return;

	for (auto &collector : G->mCollectors) {
		if (!collector.valid)
			continue;

		AdvanceCollectorFrame(&collector);

		matched = true;
		for (auto &match : collector.match_hashes) {
			if (!ResolveCollectorResource(match.source, NULL, &hash, true) ||
					hash != match.hash) {
				matched = false;
				break;
			}
		}
		if (!matched)
			continue;

		if (!ResolveCollectorResource(collector.group_slot, &group_resource, NULL, false))
			continue;
		if (!ResolveCollectorResource(collector.collect_source_slot, &source_resource, &hash, true))
			continue;
		if (!ReadCollectorCBValue(collector.collect_key, &key))
			continue;

		CollectorGroup &group = collector.groups[group_resource];
		if (!group.group_resource) {
			group.group_resource = group_resource;
			group_resource->AddRef();
		}

		auto old_record = group.records.find(key);
		if (old_record != group.records.end() && old_record->second.source)
			old_record->second.source->Release();

		CollectorRecord record;
		record.key = key;
		record.source = source_resource;
		record.source_hash = hash;
		record.byte_width = 0;
		source_resource->AddRef();
		group.records[key] = record;
		group.generation++;

		for (auto &mapping : collector.dynamic_mappings) {
			UINT mapping_key = CollectorSlotKey(mapping.source);

			mapping_resource = NULL;
			if (!ResolveCollectorResource(mapping.source, &mapping_resource, NULL, false))
				continue;
			auto old_mapping = group.mapping_sources.find(mapping_key);
			if (old_mapping != group.mapping_sources.end() && old_mapping->second)
				old_mapping->second->Release();
			mapping_resource->AddRef();
			group.mapping_sources[mapping_key] = mapping_resource;
		}

		if (G->analyse_frame)
			FrameAnalysisLog("3DMigoto Collector [%S] write group=0x%p key=%u cs-%lc%u=0x%p hash=%08x\n",
					collector.ini_section.c_str(), group_resource, key,
					collector.collect_source_slot.type, collector.collect_source_slot.slot,
					source_resource, hash);

		post_matched = true;
		for (auto &condition : collector.post_conditions) {
			uint32_t value;
			if (!ReadCollectorCBValue(condition.source, &value) ||
					value != condition.value) {
				post_matched = false;
				break;
			}
		}
		if (!collector.post_conditions.empty() && post_matched)
			context->collector_post_actions.emplace_back(&collector, group_resource);
	}
}

bool HackerContext::BuildCollectorBoneAtlas(CollectorRule *collector, ID3D11Resource *group_resource)
{
	auto group_it = collector->groups.find(group_resource);
	ID3D11Resource *atlas = NULL;
	ID3D11Buffer *atlas_buffer = NULL;
	D3D11_RESOURCE_DIMENSION dim;
	D3D11_BUFFER_DESC atlas_desc;
	UINT dst_offset = 0;

	if (group_it == collector->groups.end())
		return false;

	CollectorGroup &group = group_it->second;
	if (group.records.empty())
		return false;

	collector->atlas_resource->Substantiate(mOrigDevice1, D3D11_BIND_SHADER_RESOURCE, (D3D11_RESOURCE_MISC_FLAG)0);
	atlas = collector->atlas_resource->resource;
	if (!atlas)
		goto fail;

	atlas->GetType(&dim);
	if (dim != D3D11_RESOURCE_DIMENSION_BUFFER)
		goto fail;

	atlas_buffer = (ID3D11Buffer*)atlas;
	atlas_buffer->GetDesc(&atlas_desc);

	for (auto &record_it : group.records) {
		ID3D11Resource *src = record_it.second.source;
		ID3D11Buffer *src_buffer = NULL;
		D3D11_BUFFER_DESC src_desc;

		if (!src)
			goto fail;
		src->GetType(&dim);
		if (dim != D3D11_RESOURCE_DIMENSION_BUFFER)
			goto fail;
		src_buffer = (ID3D11Buffer*)src;
		src_buffer->GetDesc(&src_desc);
		if (dst_offset > atlas_desc.ByteWidth ||
				src_desc.ByteWidth > atlas_desc.ByteWidth - dst_offset)
			goto fail;
		record_it.second.byte_width = src_desc.ByteWidth;
		dst_offset += src_desc.ByteWidth;
	}

	dst_offset = 0;
	for (auto &record_it : group.records) {
		D3D11_BOX src_box;
		ID3D11Resource *src = record_it.second.source;

		src_box.left = 0;
		src_box.right = record_it.second.byte_width;
		src_box.top = 0;
		src_box.bottom = 1;
		src_box.front = 0;
		src_box.back = 1;
		mOrigContext1->CopySubresourceRegion(atlas, 0, dst_offset, 0, 0, src, 0, &src_box);
		dst_offset += record_it.second.byte_width;
	}

	if (G->analyse_frame)
		FrameAnalysisLog("3DMigoto Collector [%S] build group=0x%p records=%u bytes=%u -> [%S]\n",
				collector->ini_section.c_str(), group_resource,
				(unsigned)group.records.size(), dst_offset,
				collector->atlas_resource->name.c_str());
	return true;

fail:
	if (G->analyse_frame)
		FrameAnalysisLog("3DMigoto Collector [%S] build failed group=0x%p records=%u -> [%S]\n",
				collector->ini_section.c_str(), group_resource,
				(unsigned)group.records.size(),
				collector->atlas_resource ? collector->atlas_resource->name.c_str() : L"<null>");
	return false;
}

static UINT CollectorDynamicSlotCount(CollectorRule *collector)
{
	UINT slot_count = 0;

	if (!collector || collector->dynamic_mappings.empty())
		return 0;

	for (auto &mapping : collector->dynamic_mappings) {
		if (!mapping.resource || mapping.resource->dynamic_slots <= 0)
			return 0;
		if (!slot_count || (UINT)mapping.resource->dynamic_slots < slot_count)
			slot_count = (UINT)mapping.resource->dynamic_slots;
	}
	if (!slot_count)
		return 0;

	return slot_count;
}

bool HackerContext::AllocateCollectorDynamicSlots(CollectorRule *collector, ID3D11Resource *group_resource,
		UINT *current_slot, UINT *prev_slot, bool *has_prev)
{
	UINT slot_count = CollectorDynamicSlotCount(collector);
	CollectorDynamicSlotState *state = NULL;
	bool continuous = false;
	UINT next_slot = 0;

	if (current_slot)
		*current_slot = 0;
	if (prev_slot)
		*prev_slot = 0;
	if (has_prev)
		*has_prev = false;
	if (!collector || !group_resource || !slot_count)
		return false;

	state = &collector->dynamic_slot_states[group_resource];
	if (state->last_seen_frame == G->frame_no) {
		if (current_slot)
			*current_slot = state->current_slot;
		if (prev_slot)
			*prev_slot = state->prev_slot;
		if (has_prev)
			*has_prev = state->has_prev;
		return true;
	}

	continuous = state->initialized && state->last_seen_frame &&
		state->current_slot < slot_count &&
		G->frame_no - state->last_seen_frame <= 1;
	if (continuous) {
		state->prev_slot = state->current_slot;
		state->has_prev = true;
	} else {
		state->prev_slot = 0;
		state->has_prev = false;
	}

	next_slot = collector->next_dynamic_slot++ % slot_count;
	if (continuous && slot_count > 1 && next_slot == state->prev_slot)
		next_slot = collector->next_dynamic_slot++ % slot_count;
	state->current_slot = next_slot;
	if (!state->has_prev) {
		state->prev_slot = state->current_slot;
		state->has_prev = true;
	}
	state->last_seen_frame = G->frame_no;
	state->initialized = false;

	if (current_slot)
		*current_slot = state->current_slot;
	if (prev_slot)
		*prev_slot = state->prev_slot;
	if (has_prev)
		*has_prev = state->has_prev;
	return true;
}

void HackerContext::MarkCollectorDynamicSlotInitialized(CollectorRule *collector, ID3D11Resource *group_resource)
{
	auto state_it = collector->dynamic_slot_states.find(group_resource);

	if (state_it == collector->dynamic_slot_states.end())
		return;
	state_it->second.initialized = true;
	state_it->second.last_seen_frame = G->frame_no;
}

bool HackerContext::CommitCollectorDynamicMappings(CollectorRule *collector, ID3D11Resource *group_resource,
		UINT current_slot, UINT prev_slot, bool has_prev)
{
	std::unordered_map<ID3D11Resource*, CollectorGroup>::iterator group_it;
	ID3D11Resource *source = NULL;

	if (!collector)
		return false;
	group_it = collector->groups.find(group_resource);
	if (group_it == collector->groups.end())
		return false;

	ResetFastDynamicResourceMappingsForFrame();
	for (auto &mapping : collector->dynamic_mappings) {
		UINT mapping_key = CollectorSlotKey(mapping.source);
		auto source_it = group_it->second.mapping_sources.find(mapping_key);

		if (!mapping.resource || mapping.resource->dynamic_slots <= 0 ||
				current_slot >= (UINT)mapping.resource->dynamic_slots)
			return false;
		if (source_it == group_it->second.mapping_sources.end() || !source_it->second)
			return false;
	}

	for (auto &mapping : collector->dynamic_mappings) {
		UINT mapping_key = CollectorSlotKey(mapping.source);
		auto source_it = group_it->second.mapping_sources.find(mapping_key);
		UINT mapping_prev_slot = prev_slot;

		if (mapping_prev_slot >= (UINT)mapping.resource->dynamic_slots)
			mapping_prev_slot = current_slot;
		source = source_it->second;
		AddFastDynamicResourceMapping(source, mapping.resource, current_slot, mapping_prev_slot, has_prev);
		if (G->analyse_frame)
			FrameAnalysisLog("3DMigoto Collector [%S] dynamic map cs-%lc%u=0x%p -> [%S] slot=%u prev_slot=%u\n",
					collector->ini_section.c_str(), mapping.source.type, mapping.source.slot,
					source, mapping.resource->name.c_str(), current_slot, mapping_prev_slot);
	}
	return true;
}

CollectorRule *HackerContext::FindCollectorRule(const std::wstring &collector_section)
{
	for (auto &collector : G->mCollectors) {
		if (!_wcsicmp(collector.ini_section.c_str(), collector_section.c_str()))
			return &collector;
	}
	return NULL;
}

bool HackerContext::ResolveCollectorDrawSource(wchar_t stage, UINT slot, ID3D11Resource **resource)
{
	FastShaderResourceBinding *srv_binding = NULL;
	ID3D11Buffer *vb = NULL;
	UINT stride = 0;
	UINT offset = 0;

	if (resource)
		*resource = NULL;

	if (stage == L'b') {
		if (slot >= D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT)
			return false;
		if (!mCurrentVertexBuffersBindings[slot].buffer) {
			mOrigContext1->IAGetVertexBuffers(slot, 1, &vb, &stride, &offset);
			if (!vb)
				return false;
			mCurrentVertexBuffersBindings[slot].buffer = vb;
			mCurrentVertexBuffersBindings[slot].stride = stride;
			mCurrentVertexBuffersBindings[slot].offset = offset;
			mCurrentVertexBuffersBindings[slot].hash = 0;
			mCurrentVertexBuffersBindings[slot].hash_valid = false;
			mCurrentVertexBuffersBindings[slot].logical_hash = 0;
			mCurrentVertexBuffersBindings[slot].logical_hash_valid = false;
			mCurrentVertexBuffersBindings[slot].logical_resource = NULL;
			mCurrentVertexBuffersBindings[slot].logical_resource_valid = false;
			vb->Release();
		}
		if (resource)
			*resource = mCurrentVertexBuffersBindings[slot].buffer;
		return true;
	}

	if (slot >= D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT)
		return false;

	if (stage == L'v')
		srv_binding = &mFastCurrentVSSRV[slot];
	else if (stage == L'p')
		srv_binding = &mFastCurrentPSSRV[slot];
	else
		return false;

	if (srv_binding->view) {
		if (!srv_binding->resource) {
			srv_binding->view->GetResource(&srv_binding->resource);
			if (!srv_binding->resource)
				return false;
			srv_binding->resource->Release();
		}
		if (resource)
			*resource = srv_binding->resource;
		return !!srv_binding->resource;
	}

	ID3D11ShaderResourceView *view = NULL;
	ID3D11Resource *resolved = NULL;
	if (stage == L'v')
		mOrigContext1->VSGetShaderResources(slot, 1, &view);
	else
		mOrigContext1->PSGetShaderResources(slot, 1, &view);
	if (!view)
		return false;
	view->GetResource(&resolved);
	view->Release();
	if (!resolved)
		return false;
	resolved->Release();
	if (resource)
		*resource = resolved;
	return true;
}

static void LogCollectorFinalizeFailure(CollectorRule *collector, ID3D11Resource *group_resource,
		const wchar_t *reason, const wchar_t *ini_line)
{
	LogInfoW(L"WARNING: Collector finalize failed: %ls\n"
			L" - [%ls]\n"
			L" - group=0x%p command=%ls\n",
			reason,
			collector ? collector->ini_section.c_str() : L"<unknown>",
			group_resource,
			ini_line ? ini_line : L"<runtime>");
	if (G->gShowWarnings)
		LogOverlayW(LOG_WARNING, L"Collector finalize failed: %ls\n"
				L" - [%ls]\n"
				L" - group=0x%p command=%ls\n",
				reason,
				collector ? collector->ini_section.c_str() : L"<unknown>",
				group_resource,
				ini_line ? ini_line : L"<runtime>");
}

bool HackerContext::FinalizeCollectorGroup(CollectorRule *collector, ID3D11Resource *group_resource,
		DrawCallInfo *call_info, bool strict, const wchar_t *ini_line)
{
	std::unordered_map<ID3D11Resource*, CollectorGroup>::iterator group_it;
	CollectorGroup *group = NULL;
	FastTextureRestoreContext *old_restore_context = mFastTextureRestoreContext;
	FastTextureRestoreContext *restore_context = NULL;
	bool was_paused = mCollectorPaused;
	bool old_dynamic_active = false;
	UINT old_dynamic_slot = 0;
	UINT dynamic_slot = 0;
	UINT dynamic_prev_slot = 0;
	bool dynamic_has_prev = false;
	bool dynamic_pushed = false;
	bool dynamic_slots_valid = true;
	unsigned frame_no = G->frame_no ? G->frame_no : 1;

	if (!collector || !collector->valid) {
		if (strict)
			LogCollectorFinalizeFailure(collector, group_resource, L"collector is invalid", ini_line);
		return false;
	}

	AdvanceCollectorFrame(collector);
	group_it = collector->groups.find(group_resource);
	if (group_it == collector->groups.end()) {
		// Loading screens, UI transitions and some preview passes can draw before
		// the matching skin dispatch has collected this group for the frame. This
		// is a normal miss, not a configuration error, so keep it quiet while
		// preserving strict diagnostics for real finalize failures below.
		return false;
	}

	group = &group_it->second;
	if (group->records.empty()) {
		if (strict)
			LogCollectorFinalizeFailure(collector, group_resource, L"group has no collected records", ini_line);
		return false;
	}
	if (!collector->atlas_resource) {
		if (strict)
			LogCollectorFinalizeFailure(collector, group_resource, L"collector has no build resource", ini_line);
		return false;
	}

	if (group->finalized_frame == frame_no &&
			group->finalized_generation == group->generation) {
		if (G->analyse_frame)
			FrameAnalysisLog("3DMigoto Collector [%S] draw finalize reuse group=0x%p generation=%u\n",
					collector->ini_section.c_str(), group_resource, group->generation);
		return true;
	}

	if (!BuildCollectorBoneAtlas(collector, group_resource)) {
		if (strict)
			LogCollectorFinalizeFailure(collector, group_resource, L"build failed", ini_line);
		return false;
	}

	if (!collector->dynamic_mappings.empty()) {
		dynamic_slots_valid = AllocateCollectorDynamicSlots(collector,
				group_resource, &dynamic_slot, &dynamic_prev_slot, &dynamic_has_prev);
		if (!dynamic_slots_valid ||
				!CommitCollectorDynamicMappings(collector, group_resource,
					dynamic_slot, dynamic_prev_slot, dynamic_has_prev)) {
			if (strict)
				LogCollectorFinalizeFailure(collector, group_resource, L"dynamic mapping failed", ini_line);
			return false;
		}
		PushFastDynamicResourceSlot(dynamic_slot, &old_dynamic_active, &old_dynamic_slot);
		dynamic_pushed = true;
	}

	if (G->analyse_frame)
		FrameAnalysisLog("3DMigoto Collector [%S] draw finalize group=0x%p slot=%u prev_slot=%u generation=%u\n",
				collector->ini_section.c_str(), group_resource,
				dynamic_slot, dynamic_prev_slot, group->generation);

	mCollectorPaused = true;
	if (G->mFastTextureAutoRestoreDispatchSlots) {
		restore_context = new FastTextureRestoreContext(false, true);
		mFastTextureRestoreContext = restore_context;
	}
	if (!collector->post_command_list.commands.empty())
		RunCommandList(mHackerDevice, this, &collector->post_command_list, call_info, true);
	if (restore_context) {
		RestoreFastTextureTouchedSlots(*restore_context);
		if (mFastTextureRestoreContext == restore_context)
			mFastTextureRestoreContext = old_restore_context;
		delete restore_context;
	}
	if (dynamic_pushed) {
		PopFastDynamicResourceSlot(old_dynamic_active, old_dynamic_slot);
		MarkCollectorDynamicSlotInitialized(collector, group_resource);
	}
	mCollectorPaused = was_paused;

	group->finalized_frame = frame_no;
	group->finalized_generation = group->generation;
	return true;
}

bool HackerContext::FinalizeCollectorForDraw(const std::wstring &collector_section,
		wchar_t source_stage, UINT source_slot,
		CommandListState *state, const wchar_t *ini_line)
{
	CollectorRule *collector = FindCollectorRule(collector_section);
	ID3D11Resource *group_resource = NULL;

	if (!collector) {
		LogCollectorFinalizeFailure(NULL, NULL, L"collector section was not found", ini_line);
		return false;
	}

	if (!ResolveCollectorDrawSource(source_stage, source_slot, &group_resource)) {
		LogCollectorFinalizeFailure(collector, NULL, L"draw source slot was not bound", ini_line);
		return false;
	}

	return FinalizeCollectorGroup(collector, group_resource,
			state ? state->call_info : NULL, true, ini_line);
}

void HackerContext::ProcessCollectorsAfterDispatch(DispatchContext *context)
{
	if (context->collector_post_actions.empty())
		return;

	for (auto &action : context->collector_post_actions) {
		FinalizeCollectorGroup(action.collector, action.group_resource,
				&context->call_info, false, L"collector post dispatch");
		ClearCollectorGroup(action.collector, action.group_resource);
	}
	context->collector_post_actions.clear();
}

void HackerContext::ProcessFastTextureOverridesBeforeDraw(DrawContext &data)
{
	FastTextureOverrideDrawIndexedMap::iterator fast;
	FastTextureOverrideFirstIndexMap::iterator first_index_fast;
	FastTextureOverrideCandidateList::iterator candidate;
	uint32_t ib_hash;

	if (data.call_info.type != DrawCall::DrawIndexed)
		return;

	if (G->mFastTextureOverrideDrawIndexed.empty())
		return;

	fast = G->mFastTextureOverrideDrawIndexed.find(data.call_info.IndexCount);
	if (fast == G->mFastTextureOverrideDrawIndexed.end())
		return;

	first_index_fast = fast->second.find(data.call_info.FirstIndex);
	if (first_index_fast == fast->second.end())
		return;

	if (!mCurrentIndexBufferBinding.buffer) {
		ID3D11Buffer *current_ib = NULL;
		DXGI_FORMAT format = DXGI_FORMAT_UNKNOWN;
		UINT offset = 0;

		mOrigContext1->IAGetIndexBuffer(&current_ib, &format, &offset);
		if (!current_ib)
			return;
		mCurrentIndexBufferBinding.buffer = current_ib;
		mCurrentIndexBufferBinding.format = format;
		mCurrentIndexBufferBinding.offset = offset;
		mCurrentIndexBufferBinding.is_explicit = false;
		current_ib->Release();
	}

	EnterCriticalSectionPretty(&G->mCriticalSection);
		ib_hash = GetResourceHash(mCurrentIndexBufferBinding.buffer);
	LeaveCriticalSection(&G->mCriticalSection);
	if (!ib_hash)
		return;

	for (candidate = first_index_fast->second.begin(); candidate != first_index_fast->second.end(); candidate++) {
		if (candidate->hash != ib_hash)
			continue;

		if (!texture_override_matches_draw_info(candidate->texture_override, &data.call_info))
			continue;

		if (G->mFastTextureAutoRestoreDrawSlots) {
			if (!data.fast_texture_restore_context) {
				data.fast_texture_restore_context = new FastTextureRestoreContext(true, false);
				data.old_fast_texture_restore_context = mFastTextureRestoreContext;
			}
			mFastTextureRestoreContext = data.fast_texture_restore_context;
		}
		RunCommandListWithIBThis(&candidate->texture_override->command_list, &data.call_info, false);
		if (!candidate->texture_override->post_command_list.commands.empty())
			data.texture_override_post_commands.push_back(&candidate->texture_override->post_command_list);
	}
}


void HackerContext::BeforeDraw(DrawContext &data)
{
	Profiling::State profiling_state;

	if (Profiling::mode == Profiling::Mode::SUMMARY)
		Profiling::start(&profiling_state);

	// Register index buffer if it wasn't explicitly set in current indexed draw call.
	// Required for CheckTextureOverride to work for indexed draw calls that are re-using previously set IB.
	if (G->track_implicit_index_buffers)
	{
		IndexBufferBinding& b = mCurrentIndexBufferBinding;
		if (!b.is_explicit && b.buffer && data.call_info.IndexCount) {
			mOrigContext1->IASetIndexBuffer(b.buffer, b.format, b.offset);
		}
		b.is_explicit = false;
	}

	// If we are not hunting shaders, we should skip all of this shader management for a performance bump.
	if (G->hunting == HUNTING_MODE_ENABLED)
	{
		// Register currently set index and vertex buffers for browsing in Shader Hunting Mode overlay.
		if (G->track_region_hashes) 
		{
			// Register Index Buffer hash.
			IndexBufferBinding& b = mCurrentIndexBufferBinding;
			if (b.buffer && b.offset) {
				mCurrentIndexBuffer = GetRegionHash(mOrigContext1, b.buffer, b.offset, GetIndexBufferRegionSize(b.format, &data.call_info));
				RegisterVisitedIndexBuffer(mCurrentIndexBuffer);
			}
			// Update Vertex Buffers hashes.
			for (UINT i = 0; i < D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT; i++) {
				VertexBufferBinding& b = mCurrentVertexBuffersBindings[i];
				if (b.buffer && b.stride) {
					mCurrentVertexBuffers[i] = GetRegionHash(mOrigContext1, b.buffer, b.offset, GetVertexBufferRegionSize(b.stride, &data.call_info));
				}
			}
			// Register Vertex Buffers hashes under the same lock.
			EnterCriticalSectionPretty(&G->mCriticalSection);
			for (UINT i = 0; i < D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT; i++) {
				RegisterVisitedVertexBufferNoLock(mCurrentVertexBuffers[i]);
			}
			LeaveCriticalSection(&G->mCriticalSection);
		}

		UINT selectedVertexBufferPos;
		UINT selectedRenderTargetPos;
		UINT i;

		// In some cases stat collection can have a significant
		// performance impact or may result in a runaway memory leak,
		// so only do it if dump_usage is enabled.
		if (G->DumpUsage)
			RecordGraphicsShaderStats();

		EnterCriticalSectionPretty(&G->mCriticalSection);
		{
			// Selection
			for (selectedVertexBufferPos = 0; selectedVertexBufferPos < D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT; ++selectedVertexBufferPos) {
				if (G->mSelectedVertexBuffer && mCurrentVertexBuffers[selectedVertexBufferPos] == G->mSelectedVertexBuffer)
					break;
			}
			for (selectedRenderTargetPos = 0; selectedRenderTargetPos < mCurrentRenderTargets.size(); ++selectedRenderTargetPos) {
				if (mCurrentRenderTargets[selectedRenderTargetPos] == G->mSelectedRenderTarget)
					break;
			}
			if (mCurrentIndexBuffer == G->mSelectedIndexBuffer ||
				mCurrentVertexShader == G->mSelectedVertexShader ||
				mCurrentPixelShader == G->mSelectedPixelShader ||
				mCurrentGeometryShader == G->mSelectedGeometryShader ||
				mCurrentDomainShader == G->mSelectedDomainShader ||
				mCurrentHullShader == G->mSelectedHullShader ||
				selectedVertexBufferPos < D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT ||
				selectedRenderTargetPos < mCurrentRenderTargets.size())
			{
				LogDebug("  Skipping selected operation. CurrentIndexBuffer = %08lx, CurrentVertexShader = %016I64x, CurrentPixelShader = %016I64x\n",
					mCurrentIndexBuffer, mCurrentVertexShader, mCurrentPixelShader);

				// Snapshot render target list.
				if (G->mSelectedRenderTargetSnapshot != G->mSelectedRenderTarget)
				{
					G->mSelectedRenderTargetSnapshotList.clear();
					G->mSelectedRenderTargetSnapshot = G->mSelectedRenderTarget;
				}
				G->mSelectedRenderTargetSnapshotList.insert(mCurrentRenderTargets.begin(), mCurrentRenderTargets.end());
				// Snapshot info.
				for (i = 0; i < D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT; i++) {
					if (G->mSelectedVertexBuffer && mCurrentVertexBuffers[i] == G->mSelectedVertexBuffer) {
						G->mSelectedVertexBuffer_VertexShader.insert(mCurrentVertexShader);
						G->mSelectedVertexBuffer_PixelShader.insert(mCurrentPixelShader);
					}
				}
				if (G->mSelectedIndexBuffer && mCurrentIndexBuffer == G->mSelectedIndexBuffer)
				{
					G->mSelectedIndexBuffer_VertexShader.insert(mCurrentVertexShader);
					G->mSelectedIndexBuffer_PixelShader.insert(mCurrentPixelShader);
				}
				if (mCurrentVertexShader == G->mSelectedVertexShader) {
					for (i = 0; i < D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT; i++) {
						if (mCurrentVertexBuffers[i])
							G->mSelectedVertexShader_VertexBuffer.insert(mCurrentVertexBuffers[i]);
					}
					if (mCurrentIndexBuffer)
						G->mSelectedVertexShader_IndexBuffer.insert(mCurrentIndexBuffer);
				}
				if (mCurrentPixelShader == G->mSelectedPixelShader) {
					for (i = 0; i < D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT; i++) {
						if (mCurrentVertexBuffers[i])
							G->mSelectedVertexShader_VertexBuffer.insert(mCurrentVertexBuffers[i]);
					}
					if (mCurrentIndexBuffer)
						G->mSelectedPixelShader_IndexBuffer.insert(mCurrentIndexBuffer);
				}
				if (G->marking_mode == MarkingMode::SKIP)
				{
					data.call_info.skip = true;

					// If we have transferred the draw call to a custom shader via "handling =
					// skip" and "draw = from_caller" we still want a way to skip it for hunting.
					// We can't reuse call_info.skip for that, as that is also set by
					// "handling=skip", which may happen before the "draw=from_caller", so we
					// use a second skip flag specifically for hunting:
					data.call_info.hunting_skip = true;
				}
				else if (G->marking_mode == MarkingMode::PINK)
				{
					if (G->mPinkingShader)
						data.oldPixelShader = SwitchPSShader(G->mPinkingShader);
				}
			}
		}
		LeaveCriticalSection(&G->mCriticalSection);
	}

	if (!G->fix_enabled)
		goto out_profile;

	DeferredShaderReplacementBeforeDraw();

	// Override settings?
	if (!G->mShaderOverrideMap.empty()) {
		ShaderOverrideMap::iterator i;

		i = lookup_shaderoverride(mCurrentVertexShader);
		if (i != G->mShaderOverrideMap.end()) {
			data.post_commands[0] = &i->second.post_command_list;
			ProcessShaderOverride(&i->second, false, &data);
		}

		if (mCurrentHullShader) {
			i = lookup_shaderoverride(mCurrentHullShader);
			if (i != G->mShaderOverrideMap.end()) {
				data.post_commands[1] = &i->second.post_command_list;
				ProcessShaderOverride(&i->second, false, &data);
			}
		}

		if (mCurrentDomainShader) {
			i = lookup_shaderoverride(mCurrentDomainShader);
			if (i != G->mShaderOverrideMap.end()) {
				data.post_commands[2] = &i->second.post_command_list;
				ProcessShaderOverride(&i->second, false, &data);
			}
		}

		if (mCurrentGeometryShader) {
			i = lookup_shaderoverride(mCurrentGeometryShader);
			if (i != G->mShaderOverrideMap.end()) {
				data.post_commands[3] = &i->second.post_command_list;
				ProcessShaderOverride(&i->second, false, &data);
			}
		}

		i = lookup_shaderoverride(mCurrentPixelShader);
		if (i != G->mShaderOverrideMap.end()) {
			data.post_commands[4] = &i->second.post_command_list;
			ProcessShaderOverride(&i->second, true, &data);
		}
	}

	ProcessFastTextureOverridesBeforeDraw(data);

out_profile:
	if (Profiling::mode == Profiling::Mode::SUMMARY)
		Profiling::end(&profiling_state, &Profiling::draw_overhead);
}

void HackerContext::AfterDraw(DrawContext &data)
{
	int i;
	std::vector<CommandList*>::iterator post_command;
	Profiling::State profiling_state;

	if (Profiling::mode == Profiling::Mode::SUMMARY)
		Profiling::start(&profiling_state);

	if (data.call_info.skip)
		Profiling::skipped_draw_calls++;

	if (data.fast_texture_restore_context)
		mFastTextureRestoreContext = data.fast_texture_restore_context;

	for (post_command = data.texture_override_post_commands.begin();
			post_command != data.texture_override_post_commands.end();
			post_command++) {
		RunCommandListWithIBThis(*post_command, &data.call_info, true);
	}

	if (data.fast_texture_restore_context) {
		RestoreFastTextureTouchedSlots(*data.fast_texture_restore_context);
		if (mFastTextureRestoreContext == data.fast_texture_restore_context)
			mFastTextureRestoreContext = data.old_fast_texture_restore_context;
	}

	for (i = 0; i < 5; i++) {
		if (data.post_commands[i]) {
			RunCommandList(mHackerDevice, this, data.post_commands[i], &data.call_info, true);
		}
	}

	if (data.oldVertexShader) {
		ID3D11VertexShader *ret;
		ret = SwitchVSShader(data.oldVertexShader);
		data.oldVertexShader->Release();
		if (ret)
			ret->Release();
	}
	if (data.oldPixelShader) {
		ID3D11PixelShader *ret;
		ret = SwitchPSShader(data.oldPixelShader);
		data.oldPixelShader->Release();
		if (ret)
			ret->Release();
	}

	if (Profiling::mode == Profiling::Mode::SUMMARY)
		Profiling::end(&profiling_state, &Profiling::draw_overhead);
}

// -----------------------------------------------------------------------------------------------

ULONG STDMETHODCALLTYPE HackerContext::AddRef(void)
{
	return mOrigContext1->AddRef();
}


// Must set the reference that the HackerDevice uses to null, because otherwise
// we see that dead reference reused in GetImmediateContext, in FC4.

STDMETHODIMP_(ULONG) HackerContext::Release(THIS)
{
	ULONG ulRef = mOrigContext1->Release();
	LogDebug("HackerContext::Release counter=%d, this=%p\n", ulRef, this);

	if (ulRef <= 0)
	{
		LogInfo("  deleting self\n");

		if (mHackerDevice != nullptr) {
			if (mHackerDevice->GetHackerContext() == this) {
				LogInfo("  clearing mHackerDevice->mHackerContext\n");
				mHackerDevice->SetHackerContext(nullptr);
			}
		} else
			LogInfo("HackerContext::Release - mHackerDevice is NULL\n");

		delete this;
		return 0L;
	}
	return ulRef;
}

// In a strange case, Mafia 3 calls this hacky interface with the request for
// the ID3D11DeviceContext.  That's right, it calls to get the exact
// same object that it is using to call.  I swear.

HRESULT STDMETHODCALLTYPE HackerContext::QueryInterface(
	/* [in] */ REFIID riid,
	/* [iid_is][out] */ _COM_Outptr_ void __RPC_FAR *__RPC_FAR *ppvObject)
{
	LogDebug("HackerContext::QueryInterface(%s@%p) called with IID: %s\n", type_name(this), this, NameFromIID(riid).c_str());

	if (ppvObject && IsEqualIID(riid, IID_HackerContext)) {
		// This is a special case - only 3DMigoto itself should know
		// this IID, so this is us checking if it has a HackerContext.
		// There's no need to call through to DX for this one.
		AddRef();
		*ppvObject = this;
		return S_OK;
	}

	HRESULT hr = mOrigContext1->QueryInterface(riid, ppvObject);
	if (FAILED(hr))
	{
		LogDebug("  failed result = %x for %p\n", hr, ppvObject);
		return hr;
	}

	// To avoid letting the game bypass our hooked object, we need to return the 
	// HackerContext/this in this case.
	if (riid == __uuidof(ID3D11DeviceContext))
	{
		*ppvObject = this;
		LogDebug("  return HackerContext(%s@%p) wrapper of %p\n", type_name(this), this, mOrigContext1);
	}
	else if (riid == __uuidof(ID3D11DeviceContext1))
	{
		if (!G->enable_platform_update) 
		{
			LogInfo("***  returns E_NOINTERFACE as error for ID3D11DeviceContext1 (try allow_platform_update=1 if the game refuses to run).\n");
			*ppvObject = NULL;
			return E_NOINTERFACE;
		}

		// For Batman: TellTale games, they call this to fetch the DeviceContext1.
		// We need to return a hooked version as part of fleshing it out for games like this
		// that require the evil-update to run.

		// In this case, we are already an ID3D11DeviceContext1, so just return self.
		*ppvObject = this;
		LogDebug("  return HackerContext(%s@%p) wrapper of %p\n", type_name(this), this, ppvObject);
	}

	LogDebug("  returns result = %x for %p\n", hr, ppvObject);
	return hr;
}

// -----------------------------------------------------------------------------------------------

// ******************* ID3D11DeviceChild interface

// Returns our subclassed version of the Device.
// But the method signature cannot be altered.
// Since we can't alter what the object has stored, this returns just
// the superclass call.  If the object was created correctly, that should
// be a HackerDevice object.
// The previous version of this call would fetch the HackerDevice from a list
// and thus this new approach may be broken.

STDMETHODIMP_(void) HackerContext::GetDevice(THIS_
	/* [annotation] */
	__out  ID3D11Device **ppDevice)
{
	LogDebug("HackerContext::GetDevice(%s@%p) returns %p\n", type_name(this), this, mHackerDevice);

	// Fix ref counting bug that slowly eats away at the device until we
	// crash. In FC4 this can happen after about 10 minutes, or when
	// running in windowed mode during launch.
	
	// Follow our rule of always calling the original call first to ensure that
	// any side-effects (including ref counting) are activated.
	mOrigContext1->GetDevice(ppDevice);

	// Return our wrapped device though.
	if (!(G->enable_hooks & EnableHooks::DEVICE))
		*ppDevice = mHackerDevice;
}

STDMETHODIMP HackerContext::GetPrivateData(THIS_
	/* [annotation] */
	__in  REFGUID guid,
	/* [annotation] */
	__inout  UINT *pDataSize,
	/* [annotation] */
	__out_bcount_opt(*pDataSize)  void *pData)
{
	LogDebug("HackerContext::GetPrivateData(%s@%p) called with IID: %s\n", type_name(this), this, NameFromIID(guid).c_str());

	HRESULT hr = mOrigContext1->GetPrivateData(guid, pDataSize, pData);
	LogDebug("  returns result = %x, DataSize = %d\n", hr, *pDataSize);

	return hr;
}

STDMETHODIMP HackerContext::SetPrivateData(THIS_
	/* [annotation] */
	__in  REFGUID guid,
	/* [annotation] */
	__in  UINT DataSize,
	/* [annotation] */
	__in_bcount_opt(DataSize)  const void *pData)
{
	LogInfo("HackerContext::SetPrivateData(%s@%p) called with IID: %s\n", type_name(this), this, NameFromIID(guid).c_str());
	LogInfo("  DataSize = %d\n", DataSize);

	HRESULT hr = mOrigContext1->SetPrivateData(guid, DataSize, pData);
	LogInfo("  returns result = %x\n", hr);

	return hr;
}

STDMETHODIMP HackerContext::SetPrivateDataInterface(THIS_
	/* [annotation] */
	__in  REFGUID guid,
	/* [annotation] */
	__in_opt  const IUnknown *pData)
{
	LogInfo("HackerContext::SetPrivateDataInterface(%s@%p) called with IID: %s\n", type_name(this), this, NameFromIID(guid).c_str());

	HRESULT hr = mOrigContext1->SetPrivateDataInterface(guid, pData);
	LogInfo("  returns result = %x\n", hr);

	return hr;
}

// -----------------------------------------------------------------------------------------------

// ******************* ID3D11DeviceContext interface

// These first routines all the boilerplate ones that just pass through to the original context.
// They need to be here in order to pass along the calls, since there is no proper object where
// it would normally go to the superclass. 

STDMETHODIMP_(void) HackerContext::VSSetConstantBuffers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	__in_ecount(NumBuffers) ID3D11Buffer *const *ppConstantBuffers)
{
	mOrigContext1->VSSetConstantBuffers(StartSlot, NumBuffers, ppConstantBuffers);
}

bool HackerContext::MapDenyCPURead(
	ID3D11Resource *pResource,
	UINT Subresource,
	D3D11_MAP MapType,
	UINT MapFlags,
	D3D11_MAPPED_SUBRESOURCE *pMappedResource)
{
	uint32_t hash;
	TextureOverrideMap::iterator i;

	// Currently only replacing first subresource to simplify map type, and
	// only on read access as it is unclear how to handle a read/write access.
	if (Subresource != 0)
		return false;

	if (G->mTextureOverrideMap.empty())
		return false;

	EnterCriticalSectionPretty(&G->mCriticalSection);
		hash = GetResourceHash(pResource);
	LeaveCriticalSection(&G->mCriticalSection);

	i = lookup_textureoverride(hash);
	if (i == G->mTextureOverrideMap.end())
		return false;

	return i->second.begin()->deny_cpu_read;
}

// Checks resource for being an index or vertex buffer.
bool HackerContext::MapTrackRegionHashes(ID3D11Resource* pResource, D3D11_MAP MapType, D3D11_RESOURCE_DIMENSION* dim)
{
	if (MapType == D3D11_MAP_READ || *dim != D3D11_RESOURCE_DIMENSION_BUFFER)
		return false;
	ID3D11Buffer* buf = (ID3D11Buffer*)pResource;
	D3D11_BUFFER_DESC buf_desc;
	buf->GetDesc(&buf_desc);
	if (buf_desc.BindFlags & (D3D11_BIND_VERTEX_BUFFER | D3D11_BIND_INDEX_BUFFER)) {
		return true;
	}
	return false;
}

void HackerContext::TrackAndDivertMap(HRESULT map_hr, ID3D11Resource *pResource,
		UINT Subresource, D3D11_MAP MapType, UINT MapFlags,
		D3D11_MAPPED_SUBRESOURCE *pMappedResource)
{
	D3D11_RESOURCE_DIMENSION dim;
	ID3D11Buffer *buf = NULL;
	ID3D11Texture1D *tex1d = NULL;
	ID3D11Texture2D *tex2d = NULL;
	ID3D11Texture3D *tex3d = NULL;
	D3D11_BUFFER_DESC buf_desc;
	D3D11_TEXTURE1D_DESC tex1d_desc;
	D3D11_TEXTURE2D_DESC tex2d_desc;
	D3D11_TEXTURE3D_DESC tex3d_desc;
	MappedResourceInfo *map_info = NULL;
	void *replace = NULL;
	bool divertable = false, divert = false, track = false;
	bool write = false, read = false, deny = false;
	Profiling::State profiling_state;

	if (Profiling::mode == Profiling::Mode::SUMMARY)
		Profiling::start(&profiling_state);

	if (FAILED(map_hr) || !pResource || !pMappedResource || !pMappedResource->pData)
		goto out_profile;

	switch (MapType) {
		case D3D11_MAP_READ_WRITE:
			read = true;
			// Fall through
		case D3D11_MAP_WRITE_DISCARD:
			divertable = true;
			// Fall through
		case D3D11_MAP_WRITE:
		case D3D11_MAP_WRITE_NO_OVERWRITE:
			write = true;
			// We can't divert these last two since we have no way
			// to know which addresses the application wrote to,
			// and trying anyway crashes FC4. We still need the
			// hash tracking code to run on these though (necessary
			// for FC4), so we still go ahead and track the
			// mapping. We might actually be able to get rid of
			// diverting altogether for all these and only use
			// tracking - seems like it might be safe to read from
			// all these IO mapped addresses, but not sure about
			// performance or if there might be any unintended
			// consequences like uninitialised data:
			divert = track = MapTrackResourceHashUpdate(pResource, Subresource);
			break;

		case D3D11_MAP_READ:
			read = divertable = true;
			divert = deny = MapDenyCPURead(pResource, Subresource, MapType, MapFlags, pMappedResource);
			break;
	}

	pResource->GetType(&dim);

	// Divert IB or VB buffer for use in region hashes system cache.
	// Data will be copied during TrackAndDivertUnmap from allocated replacement.
	if (G->track_region_hashes) {
		if (!divert)
			divert = MapTrackRegionHashes(pResource, MapType, &dim);
	}

	if (!G->mCollectors.empty() && write && dim == D3D11_RESOURCE_DIMENSION_BUFFER &&
			IsCollectorWatchedConstantBuffer(pResource))
		track = true;

	if (!track && !divert)
		goto out_profile;

	map_info = &mMappedResources[pResource];
	map_info->mapped_writable = write;
	memcpy(&map_info->map, pMappedResource, sizeof(D3D11_MAPPED_SUBRESOURCE));

	if (dim == D3D11_RESOURCE_DIMENSION_BUFFER) {
		buf = (ID3D11Buffer*)pResource;
		buf->GetDesc(&buf_desc);
		map_info->size = buf_desc.ByteWidth;
		map_info->bind_flags = buf_desc.BindFlags;
	}

	if (!divertable || !divert)
		goto out_profile;

	switch (dim) {
		case D3D11_RESOURCE_DIMENSION_BUFFER:
			buf = (ID3D11Buffer*)pResource;
			buf->GetDesc(&buf_desc);
			map_info->size = buf_desc.ByteWidth;
			map_info->bind_flags = buf_desc.BindFlags;
			break;
		case D3D11_RESOURCE_DIMENSION_TEXTURE1D:
			tex1d = (ID3D11Texture1D*)pResource;
			tex1d->GetDesc(&tex1d_desc);
			map_info->size = dxgi_format_size(tex1d_desc.Format) * tex1d_desc.Width;
			map_info->bind_flags = tex1d_desc.BindFlags;
			break;
		case D3D11_RESOURCE_DIMENSION_TEXTURE2D:
			tex2d = (ID3D11Texture2D*)pResource;
			tex2d->GetDesc(&tex2d_desc);
			map_info->size = pMappedResource->RowPitch * tex2d_desc.Height;
			map_info->bind_flags = tex2d_desc.BindFlags;
			break;
		case D3D11_RESOURCE_DIMENSION_TEXTURE3D:
			tex3d = (ID3D11Texture3D*)pResource;
			tex3d->GetDesc(&tex3d_desc);
			map_info->size = pMappedResource->DepthPitch * tex3d_desc.Depth;
			map_info->bind_flags = tex3d_desc.BindFlags;
			break;
		default:
			goto out_profile;
	}

	replace = malloc(map_info->size);
	if (!replace) {
		LogInfo("TrackAndDivertMap out of memory\n");
		goto out_profile;
	}

	if (read && !deny)
		memcpy(replace, pMappedResource->pData, map_info->size);
	else
		memset(replace, 0, map_info->size);

	map_info->orig_pData = pMappedResource->pData;
	map_info->map.pData = replace;
	pMappedResource->pData = replace;

out_profile:
	if (Profiling::mode == Profiling::Mode::SUMMARY)
		Profiling::end(&profiling_state, &Profiling::map_overhead);
}

void UpdateResourceDataCacheFromMap(ID3D11Resource* pResource, const void* data, size_t size)
{
	if (!data || !size)
		return;

	EnterCriticalSectionPretty(&G->mCriticalSection);

	ResourceHandleInfo* info = GetResourceHandleInfo(pResource);

	if (!info) {
		LeaveCriticalSection(&G->mCriticalSection);
		return;
	}

	info->WriteDataCache(data, size);

	LeaveCriticalSection(&G->mCriticalSection);

	//LogInfo("Unmap CacheBufferData size=%d, hash=%08lx, data_hash=%08lx, pResource=0x%p\n", size, info->hash, info->cached_data_hash, pResource);
}

static ResourceHandleInfo *GetCollectorConstantBufferInfo(ID3D11Resource *resource, D3D11_BUFFER_DESC *desc)
{
	ResourceHandleInfo *info = NULL;

	if (G->mCollectors.empty() || !resource || !desc)
		return NULL;

	if (!IsCollectorWatchedConstantBuffer(resource, &info))
		return NULL;
	memcpy(desc, &info->descBuf, sizeof(D3D11_BUFFER_DESC));
	return info;
}

static void UpdateCollectorConstantBufferCache(ID3D11Resource *resource,
		const D3D11_BOX *box, const void *data)
{
	D3D11_BUFFER_DESC desc;
	ResourceHandleInfo *info = NULL;
	UINT offset = 0;
	UINT size = 0;

	if (!data)
		return;
	info = GetCollectorConstantBufferInfo(resource, &desc);
	if (!info)
		return;

	if (box) {
		if (box->right <= box->left || box->right > desc.ByteWidth)
			return;
		offset = box->left;
		size = box->right - box->left;
	} else {
		size = desc.ByteWidth;
	}

	EnterCriticalSectionPretty(&G->mCriticalSection);
		if (box) {
			if (info->cached_data_valid)
				info->WriteDataCacheRegion(data, size, offset);
			else
				info->ClearDataCache();
		} else {
			info->WriteDataCache(data, size);
		}
	LeaveCriticalSection(&G->mCriticalSection);
}

static void InvalidateCollectorConstantBufferCache(ID3D11Resource *resource)
{
	D3D11_BUFFER_DESC desc;
	ResourceHandleInfo *info = NULL;

	info = GetCollectorConstantBufferInfo(resource, &desc);
	if (!info)
		return;

	EnterCriticalSectionPretty(&G->mCriticalSection);
		info->ClearDataCache();
	LeaveCriticalSection(&G->mCriticalSection);
}

void HackerContext::TrackAndDivertUnmap(ID3D11Resource *pResource, UINT Subresource)
{
	MappedResources::iterator i;
	MappedResourceInfo *map_info = NULL;
	Profiling::State profiling_state;

	if (Profiling::mode == Profiling::Mode::SUMMARY)
		Profiling::start(&profiling_state);

	if (mMappedResources.empty())
		goto out_profile;

	i = mMappedResources.find(pResource);
	if (i == mMappedResources.end())
		goto out_profile;
	map_info = &i->second;

	if (G->track_region_hashes && map_info->bind_flags & (D3D11_BIND_VERTEX_BUFFER | D3D11_BIND_INDEX_BUFFER))
		UpdateResourceDataCacheFromMap(pResource, map_info->map.pData, map_info->size);

	if (!G->mCollectors.empty() && map_info->mapped_writable &&
			(map_info->bind_flags & D3D11_BIND_CONSTANT_BUFFER) &&
			IsCollectorWatchedConstantBuffer(pResource))
		UpdateResourceDataCacheFromMap(pResource, map_info->map.pData, map_info->size);

	if (G->track_texture_updates == 1 && Subresource == 0 && map_info->mapped_writable)
		UpdateResourceHashFromCPU(pResource, map_info->map.pData, map_info->map.RowPitch, map_info->map.DepthPitch);

	if (map_info->orig_pData) {
		// TODO: Measure performance vs. not diverting:
		if (map_info->mapped_writable)
			memcpy(map_info->orig_pData, map_info->map.pData, map_info->size);

		free(map_info->map.pData);
	}

	mMappedResources.erase(i);

out_profile:
	if (Profiling::mode == Profiling::Mode::SUMMARY)
		Profiling::end(&profiling_state, &Profiling::map_overhead);
}

STDMETHODIMP HackerContext::Map(THIS_
	/* [annotation] */
	__in  ID3D11Resource *pResource,
	/* [annotation] */
	__in  UINT Subresource,
	/* [annotation] */
	__in  D3D11_MAP MapType,
	/* [annotation] */
	__in  UINT MapFlags,
	/* [annotation] */
	__out D3D11_MAPPED_SUBRESOURCE *pMappedResource)
{
	HRESULT hr;

	hr = mOrigContext1->Map(pResource, Subresource, MapType, MapFlags, pMappedResource);

	TrackAndDivertMap(hr, pResource, Subresource, MapType, MapFlags, pMappedResource);

	return hr;
}

STDMETHODIMP_(void) HackerContext::Unmap(THIS_
	/* [annotation] */
	__in ID3D11Resource *pResource,
	/* [annotation] */
	__in  UINT Subresource)
{
	TrackAndDivertUnmap(pResource, Subresource);
	mOrigContext1->Unmap(pResource, Subresource);
}

STDMETHODIMP_(void) HackerContext::PSSetConstantBuffers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	__in_ecount(NumBuffers) ID3D11Buffer *const *ppConstantBuffers)
{
	 mOrigContext1->PSSetConstantBuffers(StartSlot, NumBuffers, ppConstantBuffers);
}

STDMETHODIMP_(void) HackerContext::IASetInputLayout(THIS_
	/* [annotation] */
	__in_opt ID3D11InputLayout *pInputLayout)
{
	 mOrigContext1->IASetInputLayout(pInputLayout);
}

STDMETHODIMP_(void) HackerContext::IASetVertexBuffers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	__in_ecount(NumBuffers)  ID3D11Buffer *const *ppVertexBuffers,
	/* [annotation] */
	__in_ecount(NumBuffers)  const UINT *pStrides,
	/* [annotation] */
	__in_ecount(NumBuffers)  const UINT *pOffsets)
{
	 mOrigContext1->IASetVertexBuffers(StartSlot, NumBuffers, ppVertexBuffers, pStrides, pOffsets);
	 bool track_fast_restore_vb = G->mFastTextureAutoRestoreDrawSlots &&
		 !G->mFastTextureOverrideDrawIndexed.empty();

	 // Register hashes of vertex buffers for browsing in Shader Hunting Mode.
	 if (G->hunting == HUNTING_MODE_ENABLED) {
		 EnterCriticalSectionPretty(&G->mCriticalSection);
		 for (UINT i = StartSlot; (i < StartSlot + NumBuffers) && (i < D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT); i++) {
			 UINT idx = i - StartSlot;
			 if (ppVertexBuffers && ppVertexBuffers[idx]) {
				 mCurrentVertexBuffers[i] = GetResourceHash(ppVertexBuffers[idx]);
				 // When hunting, save this hash as a visited vertex buffer to cycle through.
				 RegisterVisitedVertexBufferNoLock(mCurrentVertexBuffers[i]);
			 } else {
				 mCurrentVertexBuffers[i] = 0;
			 }
		 }
		 LeaveCriticalSection(&G->mCriticalSection);
	 }

	 // Store raw binding for current vertex buffers. Usage:
	 // 1. For vertex buffer region hashes support in Shader Hunting Mode (to calculate region hash in BeforeDraw, with its draw context).
	 // 2. For fast TextureOverride static slot matching.
	 if (G->track_region_hashes || !G->mFastTextureMatchVBSlots.empty() || track_fast_restore_vb) {
		 for (UINT i = StartSlot; (i < StartSlot + NumBuffers) && (i < D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT); i++) {
			UINT idx = i - StartSlot;
			if (ppVertexBuffers && ppVertexBuffers[idx]) {
				mCurrentVertexBuffersBindings[i].buffer = ppVertexBuffers[idx];
				mCurrentVertexBuffersBindings[i].offset = pOffsets ? pOffsets[idx] : 0;
				mCurrentVertexBuffersBindings[i].stride = pStrides ? pStrides[idx] : 0;
				mCurrentVertexBuffersBindings[i].hash = 0;
				mCurrentVertexBuffersBindings[i].hash_valid = false;
				mCurrentVertexBuffersBindings[i].logical_hash = 0;
				mCurrentVertexBuffersBindings[i].logical_hash_valid = false;
				mCurrentVertexBuffersBindings[i].logical_resource = NULL;
				mCurrentVertexBuffersBindings[i].logical_resource_valid = false;
			} else {
				mCurrentVertexBuffersBindings[i].buffer = NULL;
				mCurrentVertexBuffersBindings[i].offset = 0;
				mCurrentVertexBuffersBindings[i].stride = 0;
				mCurrentVertexBuffersBindings[i].hash = 0;
				mCurrentVertexBuffersBindings[i].hash_valid = false;
				mCurrentVertexBuffersBindings[i].logical_hash = 0;
				mCurrentVertexBuffersBindings[i].logical_hash_valid = false;
				mCurrentVertexBuffersBindings[i].logical_resource = NULL;
				mCurrentVertexBuffersBindings[i].logical_resource_valid = false;
			}
		 }
	 }
}

STDMETHODIMP_(void) HackerContext::GSSetConstantBuffers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	__in_ecount(NumBuffers) ID3D11Buffer *const *ppConstantBuffers)
{
	 mOrigContext1->GSSetConstantBuffers(StartSlot, NumBuffers, ppConstantBuffers);
}

STDMETHODIMP_(void) HackerContext::GSSetShader(THIS_
	/* [annotation] */
	__in_opt ID3D11GeometryShader *pShader,
	/* [annotation] */
	__in_ecount_opt(NumClassInstances) ID3D11ClassInstance *const *ppClassInstances,
	UINT NumClassInstances)
{
	SetShader<ID3D11GeometryShader, &ID3D11DeviceContext::GSSetShader>
		(pShader, ppClassInstances, NumClassInstances,
		 &G->mVisitedGeometryShaders,
		 G->mSelectedGeometryShader,
		 &mCurrentGeometryShader,
		 &mCurrentGeometryShaderHandle);
}

STDMETHODIMP_(void) HackerContext::IASetPrimitiveTopology(THIS_
	/* [annotation] */
	__in D3D11_PRIMITIVE_TOPOLOGY Topology)
{
	 mOrigContext1->IASetPrimitiveTopology(Topology);
}

STDMETHODIMP_(void) HackerContext::VSSetSamplers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - StartSlot)  UINT NumSamplers,
	/* [annotation] */
	__in_ecount(NumSamplers) ID3D11SamplerState *const *ppSamplers)
{
	 mOrigContext1->VSSetSamplers(StartSlot, NumSamplers, ppSamplers);
}

STDMETHODIMP_(void) HackerContext::PSSetSamplers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - StartSlot)  UINT NumSamplers,
	/* [annotation] */
	__in_ecount(NumSamplers) ID3D11SamplerState *const *ppSamplers)
{
	mOrigContext1->PSSetSamplers(StartSlot, NumSamplers, ppSamplers);
}

STDMETHODIMP_(void) HackerContext::Begin(THIS_
	/* [annotation] */
	__in  ID3D11Asynchronous *pAsync)
{
	mOrigContext1->Begin(pAsync);
}

STDMETHODIMP_(void) HackerContext::End(THIS_
	/* [annotation] */
	__in  ID3D11Asynchronous *pAsync)
{
	 mOrigContext1->End(pAsync);
}

STDMETHODIMP HackerContext::GetData(THIS_
	/* [annotation] */
	__in  ID3D11Asynchronous *pAsync,
	/* [annotation] */
	__out_bcount_opt(DataSize)  void *pData,
	/* [annotation] */
	__in  UINT DataSize,
	/* [annotation] */
	__in  UINT GetDataFlags)
{
	return mOrigContext1->GetData(pAsync, pData, DataSize, GetDataFlags);
}

STDMETHODIMP_(void) HackerContext::SetPredication(THIS_
	/* [annotation] */
	__in_opt ID3D11Predicate *pPredicate,
	/* [annotation] */
	__in  BOOL PredicateValue)
{
	return mOrigContext1->SetPredication(pPredicate, PredicateValue);
}

STDMETHODIMP_(void) HackerContext::GSSetShaderResources(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - StartSlot)  UINT NumViews,
	/* [annotation] */
	__in_ecount(NumViews) ID3D11ShaderResourceView *const *ppShaderResourceViews)
{
	SetShaderResources<&ID3D11DeviceContext::GSSetShaderResources>(StartSlot, NumViews, ppShaderResourceViews);
}

STDMETHODIMP_(void) HackerContext::GSSetSamplers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - StartSlot)  UINT NumSamplers,
	/* [annotation] */
	__in_ecount(NumSamplers) ID3D11SamplerState *const *ppSamplers)
{
	 mOrigContext1->GSSetSamplers(StartSlot, NumSamplers, ppSamplers);
}

STDMETHODIMP_(void) HackerContext::OMSetBlendState(THIS_
	/* [annotation] */
	__in_opt  ID3D11BlendState *pBlendState,
	/* [annotation] */
	__in_opt  const FLOAT BlendFactor[4],
	/* [annotation] */
	__in  UINT SampleMask)
{
	 mOrigContext1->OMSetBlendState(pBlendState, BlendFactor, SampleMask);
}

STDMETHODIMP_(void) HackerContext::OMSetDepthStencilState(THIS_
	/* [annotation] */
	__in_opt  ID3D11DepthStencilState *pDepthStencilState,
	/* [annotation] */
	__in  UINT StencilRef)
{
	 mOrigContext1->OMSetDepthStencilState(pDepthStencilState, StencilRef);
}

STDMETHODIMP_(void) HackerContext::SOSetTargets(THIS_
	/* [annotation] */
	__in_range(0, D3D11_SO_BUFFER_SLOT_COUNT)  UINT NumBuffers,
	/* [annotation] */
	__in_ecount_opt(NumBuffers)  ID3D11Buffer *const *ppSOTargets,
	/* [annotation] */
	__in_ecount_opt(NumBuffers)  const UINT *pOffsets)
{
	 mOrigContext1->SOSetTargets(NumBuffers, ppSOTargets, pOffsets);
}

bool HackerContext::BeforeDispatch(DispatchContext *context)
{
	bool run_original = true;

	if (G->hunting == HUNTING_MODE_ENABLED) {
		if (G->DumpUsage)
			RecordComputeShaderStats();

		if (mCurrentComputeShader == G->mSelectedComputeShader) {
			if (G->marking_mode == MarkingMode::SKIP)
				return false;
		}
	}

	if (!G->fix_enabled)
		return true;

	DeferredShaderReplacementBeforeDispatch();

	// Override settings?
	if (!G->mShaderOverrideMap.empty()) {
		ShaderOverrideMap::iterator i;

		i = lookup_shaderoverride(mCurrentComputeShader);
		if (i != G->mShaderOverrideMap.end()) {
			context->post_commands = &i->second.post_command_list;
			// XXX: Not using ProcessShaderOverride() as a
			// lot of it's logic doesn't really apply to
			// compute shaders. The main thing we care
			// about is the command list, so just run that:
			RunCommandList(mHackerDevice, this, &i->second.command_list, &context->call_info, false);
			run_original = !context->call_info.skip;
		}
	}

	if (run_original)
		ProcessCollectorsBeforeDispatch(context);

	return run_original;
}

void HackerContext::AfterDispatch(DispatchContext *context)
{
	ProcessCollectorsAfterDispatch(context);

	if (context->post_commands)
		RunCommandList(mHackerDevice, this, context->post_commands, &context->call_info, true);
}

STDMETHODIMP_(void) HackerContext::Dispatch(THIS_
	/* [annotation] */
	__in  UINT ThreadGroupCountX,
	/* [annotation] */
	__in  UINT ThreadGroupCountY,
	/* [annotation] */
	__in  UINT ThreadGroupCountZ)
{
	DispatchContext context{ThreadGroupCountX, ThreadGroupCountY, ThreadGroupCountZ};

	if (BeforeDispatch(&context))
		mOrigContext1->Dispatch(ThreadGroupCountX, ThreadGroupCountY, ThreadGroupCountZ);
	else
		Profiling::skipped_draw_calls++;

	AfterDispatch(&context);
}

STDMETHODIMP_(void) HackerContext::DispatchIndirect(THIS_
	/* [annotation] */
	__in  ID3D11Buffer *pBufferForArgs,
	/* [annotation] */
	__in  UINT AlignedByteOffsetForArgs)
{
	DispatchContext context{&pBufferForArgs, AlignedByteOffsetForArgs};

	if (BeforeDispatch(&context))
		mOrigContext1->DispatchIndirect(pBufferForArgs, AlignedByteOffsetForArgs);
	else
		Profiling::skipped_draw_calls++;

	AfterDispatch(&context);
}

STDMETHODIMP_(void) HackerContext::RSSetState(THIS_
	/* [annotation] */
	__in_opt  ID3D11RasterizerState *pRasterizerState)
{
	 mOrigContext1->RSSetState(pRasterizerState);
}

STDMETHODIMP_(void) HackerContext::RSSetViewports(THIS_
	/* [annotation] */
	__in_range(0, D3D11_VIEWPORT_AND_SCISSORRECT_OBJECT_COUNT_PER_PIPELINE)  UINT NumViewports,
	/* [annotation] */
	__in_ecount_opt(NumViewports)  const D3D11_VIEWPORT *pViewports)
{
	 mOrigContext1->RSSetViewports(NumViewports, pViewports);
}

STDMETHODIMP_(void) HackerContext::RSSetScissorRects(THIS_
	/* [annotation] */
	__in_range(0, D3D11_VIEWPORT_AND_SCISSORRECT_OBJECT_COUNT_PER_PIPELINE)  UINT NumRects,
	/* [annotation] */
	__in_ecount_opt(NumRects)  const D3D11_RECT *pRects)
{
	 mOrigContext1->RSSetScissorRects(NumRects, pRects);
}

/*
 * Used for CryEngine games like Lichdom that copy a 2D rectangle from the
 * colour render target to a texture as an input for transparent refraction
 * effects. Expands the rectange to the full width.
 */
bool HackerContext::ExpandRegionCopy(ID3D11Resource *pDstResource, UINT DstX,
		UINT DstY, ID3D11Resource *pSrcResource, const D3D11_BOX *pSrcBox,
		UINT *replaceDstX, D3D11_BOX *replaceBox)
{
	ID3D11Texture2D *srcTex = (ID3D11Texture2D*)pSrcResource;
	ID3D11Texture2D *dstTex = (ID3D11Texture2D*)pDstResource;
	D3D11_TEXTURE2D_DESC srcDesc, dstDesc;
	D3D11_RESOURCE_DIMENSION srcDim, dstDim;
	uint32_t srcHash, dstHash;
	TextureOverrideMap::iterator i;

	if (!pSrcResource || !pDstResource || !pSrcBox)
		return false;

	pSrcResource->GetType(&srcDim);
	pDstResource->GetType(&dstDim);
	if (srcDim != dstDim || srcDim != D3D11_RESOURCE_DIMENSION_TEXTURE2D)
		return false;

	srcTex->GetDesc(&srcDesc);
	dstTex->GetDesc(&dstDesc);
	EnterCriticalSectionPretty(&G->mCriticalSection);
		srcHash = GetResourceHash(srcTex);
		dstHash = GetResourceHash(dstTex);
	LeaveCriticalSection(&G->mCriticalSection);

	LogDebug("CopySubresourceRegion %08lx (%u:%u x %u:%u / %u x %u) -> %08lx (%u x %u / %u x %u)\n",
			srcHash, pSrcBox->left, pSrcBox->right, pSrcBox->top, pSrcBox->bottom, srcDesc.Width, srcDesc.Height, 
			dstHash, DstX, DstY, dstDesc.Width, dstDesc.Height);

	i = lookup_textureoverride(dstHash);
	if (i == G->mTextureOverrideMap.end())
		return false;

	if (!i->second.begin()->expand_region_copy)
		return false;

	memcpy(replaceBox, pSrcBox, sizeof(D3D11_BOX));
	*replaceDstX = 0;
	replaceBox->left = 0;
	replaceBox->right = dstDesc.Width;

	return true;
}

// Replicate current region copy on cached data for region hash tracking system.
// Useful when game constructs semi-static buffer out of multiple resources that are set via Map().
void CopySubresourceRegionCache(ID3D11Resource* pSrcResource, ID3D11Resource* pDstResource, UINT DstX, const D3D11_BOX* pSrcBox)
{
	D3D11_RESOURCE_DIMENSION dim;
	pDstResource->GetType(&dim);
	if (dim != D3D11_RESOURCE_DIMENSION_BUFFER)
		return;

	UINT src_offset = 0;
	UINT region_size = 0;

	// Calculate src data copy range.
	if (pSrcBox) {
		// Use range from D3D11_BOX.
		src_offset = pSrcBox->left;
		region_size = pSrcBox->right - pSrcBox->left;
	}

	EnterCriticalSectionPretty(&G->mCriticalSection);

	ResourceHandleInfo* src_info = GetResourceHandleInfo(pSrcResource);
	ResourceHandleInfo* dst_info = GetResourceHandleInfo(pDstResource);

	if (!src_info || !dst_info) {
		LeaveCriticalSection(&G->mCriticalSection);
		return;
	}

	UINT src_size = (UINT)src_info->cached_data.size();

	if (!src_info->cached_data_valid || src_offset + region_size > src_size) {
		// Copy is happening from uncached data -> reset dst cache and leave it to slow fallback path.
		dst_info->ClearDataCache();
		LeaveCriticalSection(&G->mCriticalSection);
		return;
	}

	// If range is not specified, we must copy the entire src buffer.
	if (!region_size)
		region_size = src_size;

	// Initialize new cache of dst size.
	if (!dst_info->cached_data_size) {
		D3D11_BUFFER_DESC dst_desc;
		((ID3D11Buffer*)pDstResource)->GetDesc(&dst_desc);
		dst_info->InitializeDataCache(dst_desc.ByteWidth);
	}

	dst_info->WriteDataCacheRegion(src_info->cached_data.data() + src_offset, region_size, DstX);

	//dst_info->cached_data_hash = crc32c_hw(0, dst_info->cached_data.data(), dst_desc.ByteWidth);

	LeaveCriticalSection(&G->mCriticalSection);

	//LogInfo("CopySubresourceRegion CacheBufferData region_size=%d, src_offset=%d, dst_offset=%d, src_hash=%08lx, src_data_hash=%08lx, dst_hash=%08lx, dst_data_hash=%08lx, srcResource=0x%p, dstResource=0x%p\n",
	//	region_size, src_offset, DstX, src_info->hash, src_info->cached_data_hash, dst_info->hash, dst_info->cached_data_hash, pSrcResource, pDstResource);
}

STDMETHODIMP_(void) HackerContext::CopySubresourceRegion(THIS_
	/* [annotation] */
	__in  ID3D11Resource *pDstResource,
	/* [annotation] */
	__in  UINT DstSubresource,
	/* [annotation] */
	__in  UINT DstX,
	/* [annotation] */
	__in  UINT DstY,
	/* [annotation] */
	__in  UINT DstZ,
	/* [annotation] */
	__in  ID3D11Resource *pSrcResource,
	/* [annotation] */
	__in  UINT SrcSubresource,
	/* [annotation] */
	__in_opt  const D3D11_BOX *pSrcBox)
{
	D3D11_BOX replaceSrcBox;
	UINT replaceDstX = DstX;

	if (G->hunting && G->track_texture_updates != 2) { // Any hunting mode - want to catch hash contamination even while soft disabled
		MarkResourceHashContaminated(pDstResource, DstSubresource, pSrcResource, SrcSubresource, 'S', DstX, DstY, DstZ, pSrcBox);
	}

	if (ExpandRegionCopy(pDstResource, DstX, DstY, pSrcResource, pSrcBox, &replaceDstX, &replaceSrcBox))
		pSrcBox = &replaceSrcBox;

	 mOrigContext1->CopySubresourceRegion(pDstResource, DstSubresource, replaceDstX, DstY, DstZ,
		pSrcResource, SrcSubresource, pSrcBox);

	InvalidateCollectorConstantBufferCache(pDstResource);

	// We only update the destination resource hash when the entire
	// subresource 0 is updated and pSrcBox is NULL. We could check if the
	// pSrcBox fills the entire resource, but if the game is using pSrcBox
	// it stands to reason that it won't always fill the entire resource
	// and the hashes might be less predictable. Possibly something to
	// enable as an option in the future if there is a proven need.
	if (G->track_texture_updates == 1 && DstSubresource == 0 && DstX == 0 && DstY == 0 && DstZ == 0 && pSrcBox == NULL)
		PropagateResourceHash(pDstResource, pSrcResource);

	if (G->track_region_hashes)
		CopySubresourceRegionCache(pSrcResource, pDstResource, DstX, pSrcBox);
}

STDMETHODIMP_(void) HackerContext::CopyResource(THIS_
	/* [annotation] */
	__in  ID3D11Resource *pDstResource,
	/* [annotation] */
	__in  ID3D11Resource *pSrcResource)
{
	if (G->hunting && G->track_texture_updates != 2) { // Any hunting mode - want to catch hash contamination even while soft disabled
		MarkResourceHashContaminated(pDstResource, 0, pSrcResource, 0, 'C', 0, 0, 0, NULL);
	}

	if (G->track_region_hashes) {
		ClearResourceRegionHashCache(pDstResource);
	}

	TextureOverrideMatches matches;
	find_texture_overrides_for_resource(pDstResource, &matches, NULL);

	if (!matches.empty()) {
		// Use CopySubresourceRegion when copying to resized buffer
		// Otherwise CopyResource fails on buffers size mismatch

		TextureOverride* textureOverride = NULL;
		int override_byte_width = -1;

		for (unsigned i = 0; i < matches.size(); i++) {
			textureOverride = matches[i];
			if (textureOverride->override_byte_width > override_byte_width) {
				override_byte_width = textureOverride->override_byte_width;
			}
		}

		if (override_byte_width != -1) {
			mOrigContext1->CopySubresourceRegion(
				pDstResource,           // pDstResource
				0,                      // DstSubresource (0 for buffers)
				0,                      // DstX (byte offset into destination buffer)
				0, 0,                   // DstY, DstZ (must be 0 for buffer)
				pSrcResource,           // pSrcResource
				0,                      // SrcSubresource (0 for buffers)
				NULL                    // pSrcBox (can be NULL to copy whole buffer)
			);

			InvalidateCollectorConstantBufferCache(pDstResource);

			if (G->track_texture_updates == 1)
				PropagateResourceHash(pDstResource, pSrcResource);

			return;
		}
	}
	
	mOrigContext1->CopyResource(pDstResource, pSrcResource);

	InvalidateCollectorConstantBufferCache(pDstResource);

	if (G->track_texture_updates == 1)
		PropagateResourceHash(pDstResource, pSrcResource);
}

STDMETHODIMP_(void) HackerContext::UpdateSubresource(THIS_
	/* [annotation] */
	__in  ID3D11Resource *pDstResource,
	/* [annotation] */
	__in  UINT DstSubresource,
	/* [annotation] */
	__in_opt  const D3D11_BOX *pDstBox,
	/* [annotation] */
	__in  const void *pSrcData,
	/* [annotation] */
	__in  UINT SrcRowPitch,
	/* [annotation] */
	__in  UINT SrcDepthPitch)
{
	if (G->hunting && G->track_texture_updates != 2) { // Any hunting mode - want to catch hash contamination even while soft disabled
		MarkResourceHashContaminated(pDstResource, DstSubresource, NULL, 0, 'U', 0, 0, 0, NULL);
	}

	if (G->track_region_hashes) {
		ClearResourceRegionHashCache(pDstResource);
	}

	 mOrigContext1->UpdateSubresource(pDstResource, DstSubresource, pDstBox, pSrcData, SrcRowPitch,
		SrcDepthPitch);

	if (DstSubresource == 0)
		UpdateCollectorConstantBufferCache(pDstResource, pDstBox, pSrcData);

	// We only update the destination resource hash when the entire
	// subresource 0 is updated and pDstBox is NULL. We could check if the
	// pDstBox fills the entire resource, but if the game is using pDstBox
	// it stands to reason that it won't always fill the entire resource
	// and the hashes might be less predictable. Possibly something to
	// enable as an option in the future if there is a proven need.
	if (G->track_texture_updates == 1 && DstSubresource == 0 && pDstBox == NULL)
		UpdateResourceHashFromCPU(pDstResource, pSrcData, SrcRowPitch, SrcDepthPitch);
}

STDMETHODIMP_(void) HackerContext::CopyStructureCount(THIS_
	/* [annotation] */
	__in  ID3D11Buffer *pDstBuffer,
	/* [annotation] */
	__in  UINT DstAlignedByteOffset,
	/* [annotation] */
	__in  ID3D11UnorderedAccessView *pSrcView)
{
	 mOrigContext1->CopyStructureCount(pDstBuffer, DstAlignedByteOffset, pSrcView);
}

STDMETHODIMP_(void) HackerContext::ClearUnorderedAccessViewUint(THIS_
	/* [annotation] */
	__in  ID3D11UnorderedAccessView *pUnorderedAccessView,
	/* [annotation] */
	__in  const UINT Values[4])
{
	RunViewCommandList(mHackerDevice, this, &G->clear_uav_uint_command_list, pUnorderedAccessView, false);
	mOrigContext1->ClearUnorderedAccessViewUint(pUnorderedAccessView, Values);
	RunViewCommandList(mHackerDevice, this, &G->post_clear_uav_uint_command_list, pUnorderedAccessView, true);
}

STDMETHODIMP_(void) HackerContext::ClearUnorderedAccessViewFloat(THIS_
	/* [annotation] */
	__in  ID3D11UnorderedAccessView *pUnorderedAccessView,
	/* [annotation] */
	__in  const FLOAT Values[4])
{
	RunViewCommandList(mHackerDevice, this, &G->clear_uav_float_command_list, pUnorderedAccessView, false);
	mOrigContext1->ClearUnorderedAccessViewFloat(pUnorderedAccessView, Values);
	RunViewCommandList(mHackerDevice, this, &G->post_clear_uav_float_command_list, pUnorderedAccessView, true);
}

STDMETHODIMP_(void) HackerContext::ClearDepthStencilView(THIS_
	/* [annotation] */
	__in  ID3D11DepthStencilView *pDepthStencilView,
	/* [annotation] */
	__in  UINT ClearFlags,
	/* [annotation] */
	__in  FLOAT Depth,
	/* [annotation] */
	__in  UINT8 Stencil)
{
	RunViewCommandList(mHackerDevice, this, &G->clear_dsv_command_list, pDepthStencilView, false);
	mOrigContext1->ClearDepthStencilView(pDepthStencilView, ClearFlags, Depth, Stencil);
	RunViewCommandList(mHackerDevice, this, &G->post_clear_dsv_command_list, pDepthStencilView, true);
}

STDMETHODIMP_(void) HackerContext::GenerateMips(THIS_
	/* [annotation] */
	__in  ID3D11ShaderResourceView *pShaderResourceView)
{
	 mOrigContext1->GenerateMips(pShaderResourceView);
}

STDMETHODIMP_(void) HackerContext::SetResourceMinLOD(THIS_
	/* [annotation] */
	__in  ID3D11Resource *pResource,
	FLOAT MinLOD)
{
	 mOrigContext1->SetResourceMinLOD(pResource, MinLOD);
}

STDMETHODIMP_(FLOAT) HackerContext::GetResourceMinLOD(THIS_
	/* [annotation] */
	__in  ID3D11Resource *pResource)
{
	FLOAT ret = mOrigContext1->GetResourceMinLOD(pResource);

	return ret;
}

STDMETHODIMP_(void) HackerContext::ResolveSubresource(THIS_
	/* [annotation] */
	__in  ID3D11Resource *pDstResource,
	/* [annotation] */
	__in  UINT DstSubresource,
	/* [annotation] */
	__in  ID3D11Resource *pSrcResource,
	/* [annotation] */
	__in  UINT SrcSubresource,
	/* [annotation] */
	__in  DXGI_FORMAT Format)
{
	 mOrigContext1->ResolveSubresource(pDstResource, DstSubresource, pSrcResource, SrcSubresource,
		Format);
}

STDMETHODIMP_(void) HackerContext::ExecuteCommandList(THIS_
	/* [annotation] */
	__in  ID3D11CommandList *pCommandList,
	BOOL RestoreContextState)
{
	if (G->deferred_contexts_enabled)
		mOrigContext1->ExecuteCommandList(pCommandList, RestoreContextState);

	if (!RestoreContextState) {
		// This is equivalent to calling ClearState() afterwards, so we
		// need to rebind the 3DMigoto resources now. See also
		// FinishCommandList's RestoreDeferredContextState:
		memset(mCollectorCurrentCSSRV, 0, sizeof(mCollectorCurrentCSSRV));
		memset(mCollectorCurrentCSUAV, 0, sizeof(mCollectorCurrentCSUAV));
		memset(mCollectorCurrentCSCB, 0, sizeof(mCollectorCurrentCSCB));
		Bind3DMigotoResources();
	}
}

STDMETHODIMP_(void) HackerContext::HSSetShaderResources(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - StartSlot)  UINT NumViews,
	/* [annotation] */
	__in_ecount(NumViews)  ID3D11ShaderResourceView *const *ppShaderResourceViews)
{
	SetShaderResources<&ID3D11DeviceContext::HSSetShaderResources>(StartSlot, NumViews, ppShaderResourceViews);
}

STDMETHODIMP_(void) HackerContext::HSSetShader(THIS_
	/* [annotation] */
	__in_opt  ID3D11HullShader *pHullShader,
	/* [annotation] */
	__in_ecount_opt(NumClassInstances)  ID3D11ClassInstance *const *ppClassInstances,
	UINT NumClassInstances)
{
	SetShader<ID3D11HullShader, &ID3D11DeviceContext::HSSetShader>
		(pHullShader, ppClassInstances, NumClassInstances,
		 &G->mVisitedHullShaders,
		 G->mSelectedHullShader,
		 &mCurrentHullShader,
		 &mCurrentHullShaderHandle);
}

STDMETHODIMP_(void) HackerContext::HSSetSamplers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - StartSlot)  UINT NumSamplers,
	/* [annotation] */
	__in_ecount(NumSamplers)  ID3D11SamplerState *const *ppSamplers)
{
	 mOrigContext1->HSSetSamplers(StartSlot, NumSamplers, ppSamplers);
}

STDMETHODIMP_(void) HackerContext::HSSetConstantBuffers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	__in_ecount(NumBuffers)  ID3D11Buffer *const *ppConstantBuffers)
{
	 mOrigContext1->HSSetConstantBuffers(StartSlot, NumBuffers, ppConstantBuffers);
}

STDMETHODIMP_(void) HackerContext::DSSetShaderResources(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - StartSlot)  UINT NumViews,
	/* [annotation] */
	__in_ecount(NumViews)  ID3D11ShaderResourceView *const *ppShaderResourceViews)
{
	SetShaderResources<&ID3D11DeviceContext::DSSetShaderResources>(StartSlot, NumViews, ppShaderResourceViews);
}

STDMETHODIMP_(void) HackerContext::DSSetShader(THIS_
	/* [annotation] */
	__in_opt  ID3D11DomainShader *pDomainShader,
	/* [annotation] */
	__in_ecount_opt(NumClassInstances)  ID3D11ClassInstance *const *ppClassInstances,
	UINT NumClassInstances)
{
	SetShader<ID3D11DomainShader, &ID3D11DeviceContext::DSSetShader>
		(pDomainShader, ppClassInstances, NumClassInstances,
		 &G->mVisitedDomainShaders,
		 G->mSelectedDomainShader,
		 &mCurrentDomainShader,
		 &mCurrentDomainShaderHandle);
}

STDMETHODIMP_(void) HackerContext::DSSetSamplers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - StartSlot)  UINT NumSamplers,
	/* [annotation] */
	__in_ecount(NumSamplers)  ID3D11SamplerState *const *ppSamplers)
{
	 mOrigContext1->DSSetSamplers(StartSlot, NumSamplers, ppSamplers);
}

STDMETHODIMP_(void) HackerContext::DSSetConstantBuffers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	__in_ecount(NumBuffers)  ID3D11Buffer *const *ppConstantBuffers)
{
	 mOrigContext1->DSSetConstantBuffers(StartSlot, NumBuffers, ppConstantBuffers);
}

STDMETHODIMP_(void) HackerContext::CSSetShaderResources(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - StartSlot)  UINT NumViews,
	/* [annotation] */
	__in_ecount(NumViews)  ID3D11ShaderResourceView *const *ppShaderResourceViews)
{
	SetShaderResources<&ID3D11DeviceContext::CSSetShaderResources>(StartSlot, NumViews, ppShaderResourceViews);
	TrackCollectorCSShaderResources(StartSlot, NumViews, ppShaderResourceViews);
}

STDMETHODIMP_(void) HackerContext::CSSetUnorderedAccessViews(THIS_
	/* [annotation] */
	__in_range(0, D3D11_PS_CS_UAV_REGISTER_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_PS_CS_UAV_REGISTER_COUNT - StartSlot)  UINT NumUAVs,
	/* [annotation] */
	__in_ecount(NumUAVs)  ID3D11UnorderedAccessView *const *ppUnorderedAccessViews,
	/* [annotation] */
	__in_ecount(NumUAVs)  const UINT *pUAVInitialCounts)
{
	if (ppUnorderedAccessViews) {
		// TODO: Record stats on unordered access view usage
		for (UINT i = 0; i < NumUAVs; ++i) {
			if (!ppUnorderedAccessViews[i])
				continue;
			// TODO: Record stats
		}
	}

	mOrigContext1->CSSetUnorderedAccessViews(StartSlot, NumUAVs, ppUnorderedAccessViews, pUAVInitialCounts);
	TrackCollectorCSUnorderedAccessViews(StartSlot, NumUAVs, ppUnorderedAccessViews);
}


// C++ function template of common code shared by all XXSetShader functions:
template <class ID3D11Shader,
	 void (__stdcall ID3D11DeviceContext::*OrigSetShader)(THIS_
			 ID3D11Shader *pShader,
			 ID3D11ClassInstance *const *ppClassInstances,
			 UINT NumClassInstances)
	 >
STDMETHODIMP_(void) HackerContext::SetShader(THIS_
	/* [annotation] */
	__in_opt ID3D11Shader *pShader,
	/* [annotation] */
	__in_ecount_opt(NumClassInstances) ID3D11ClassInstance *const *ppClassInstances,
	UINT NumClassInstances,
	std::set<UINT64> *visitedShaders,
	UINT64 selectedShader,
	UINT64 *currentShaderHash,
	ID3D11Shader **currentShaderHandle)
{
	ID3D11Shader *repl_shader = pShader;
	ID3D11Shader *reloaded_shader = NULL;

	// Always update the current shader handle no matter what so we can
	// reliably check if a shader of a given type is bound and for certain
	// types of old style filtering:
	*currentShaderHandle = pShader;

	if (pShader) {
		// Store as current shader. Need to do this even while
		// not hunting for ShaderOverride section in BeforeDraw
		// We also set the current shader hash, but as an optimization,
		// we skip the lookup if there are no ShaderOverride The
		// lookup/find takes measurable amounts of CPU time.
		//
		// grumble grumble this optimisation caught me out *TWICE* grumble grumble -DSS
		if (!G->mShaderOverrideMap.empty() || !shader_regex_groups.empty() || (G->hunting == HUNTING_MODE_ENABLED)) {
			ShaderMap::iterator i = lookup_shader_hash(pShader);
			if (i != G->mShaders.end()) {
				*currentShaderHash = i->second;
				LogDebug("  shader found: handle = %p, hash = %016I64x\n", *currentShaderHandle, *currentShaderHash);

				if ((G->hunting == HUNTING_MODE_ENABLED) && visitedShaders) {
					EnterCriticalSectionPretty(&G->mCriticalSection);
					visitedShaders->insert(i->second);
					LeaveCriticalSection(&G->mCriticalSection);
				}
			}
			else
				LogDebug("  shader %p not found\n", pShader);
		} else {
			// Not accurate, but if we have a bug where we
			// reference this at least make sure we don't use the
			// *wrong* hash
			*currentShaderHash = 0;
		}

		// If the shader has been live reloaded from ShaderFixes, use the new one
		// No longer conditional on G->hunting now that hunting may be soft enabled via key binding
		EnterCriticalSectionPretty(&G->mCriticalSection);
		{
			ShaderReloadMap::iterator it = lookup_reloaded_shader(pShader);
			if (it != G->mReloadedShaders.end() && it->second.replacement != NULL) {
				reloaded_shader = (ID3D11Shader*)it->second.replacement;
				reloaded_shader->AddRef();
			}
		}
		LeaveCriticalSection(&G->mCriticalSection);

		if (reloaded_shader != NULL) {
			LogDebug("  shader replaced by: %p\n", reloaded_shader);

			// It might make sense to Release() the original shader, to recover memory on GPU
			//   -Bo3b
			// No - we're already not incrementing the refcount since we don't bind it, and if we
			// released the original it would mean the game has an invalid pointer and can crash.
			// I wouldn't worry too much about GPU memory usage beyond leaks - the driver has a
			// full virtual memory system and can swap rarely used resources out to system memory.
			// If we did want to do better here we could return a wrapper object when the game
			// creates the original shader, and manage original/replaced/reverted/etc from there.
			//   -DSS
			repl_shader = reloaded_shader;
		}

		if (G->hunting == HUNTING_MODE_ENABLED) {
			// Replacement map.
			if (G->marking_mode == MarkingMode::ORIGINAL || !G->fix_enabled) {
				ShaderReplacementMap::iterator j = lookup_original_shader(pShader);
				if ((selectedShader == *currentShaderHash || !G->fix_enabled) && j != G->mOriginalShaders.end()) {
					repl_shader = (ID3D11Shader*)j->second;
				}
			}
		}

	} else {
		*currentShaderHash = 0;
	}

	// Call through to original XXSetShader, but pShader may have been replaced.
	(mOrigContext1->*OrigSetShader)(repl_shader, ppClassInstances, NumClassInstances);
	if (reloaded_shader)
		reloaded_shader->Release();
}

STDMETHODIMP_(void) HackerContext::CSSetShader(THIS_
	/* [annotation] */
	__in_opt  ID3D11ComputeShader *pComputeShader,
	/* [annotation] */
	__in_ecount_opt(NumClassInstances)  ID3D11ClassInstance *const *ppClassInstances,
	UINT NumClassInstances)
{
	SetShader<ID3D11ComputeShader, &ID3D11DeviceContext::CSSetShader>
		(pComputeShader, ppClassInstances, NumClassInstances,
		 &G->mVisitedComputeShaders,
		 G->mSelectedComputeShader,
		 &mCurrentComputeShader,
		 &mCurrentComputeShaderHandle);
}

STDMETHODIMP_(void) HackerContext::CSSetSamplers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - StartSlot)  UINT NumSamplers,
	/* [annotation] */
	__in_ecount(NumSamplers)  ID3D11SamplerState *const *ppSamplers)
{
	 mOrigContext1->CSSetSamplers(StartSlot, NumSamplers, ppSamplers);
}

STDMETHODIMP_(void) HackerContext::CSSetConstantBuffers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	__in_ecount(NumBuffers)  ID3D11Buffer *const *ppConstantBuffers)
{
	 mOrigContext1->CSSetConstantBuffers(StartSlot, NumBuffers, ppConstantBuffers);
	 TrackCollectorCSConstantBuffers(StartSlot, NumBuffers, ppConstantBuffers);
}

STDMETHODIMP_(void) HackerContext::VSGetConstantBuffers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	__out_ecount(NumBuffers)  ID3D11Buffer **ppConstantBuffers)
{
	 mOrigContext1->VSGetConstantBuffers(StartSlot, NumBuffers, ppConstantBuffers);
}

STDMETHODIMP_(void) HackerContext::PSGetShaderResources(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - StartSlot)  UINT NumViews,
	/* [annotation] */
	__out_ecount(NumViews)  ID3D11ShaderResourceView **ppShaderResourceViews)
{
	 mOrigContext1->PSGetShaderResources(StartSlot, NumViews, ppShaderResourceViews);
}

STDMETHODIMP_(void) HackerContext::PSGetShader(THIS_
	/* [annotation] */
	__out  ID3D11PixelShader **ppPixelShader,
	/* [annotation] */
	__out_ecount_opt(*pNumClassInstances)  ID3D11ClassInstance **ppClassInstances,
	/* [annotation] */
	__inout_opt  UINT *pNumClassInstances)
{
	 mOrigContext1->PSGetShader(ppPixelShader, ppClassInstances, pNumClassInstances);
}

STDMETHODIMP_(void) HackerContext::PSGetSamplers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - StartSlot)  UINT NumSamplers,
	/* [annotation] */
	__out_ecount(NumSamplers)  ID3D11SamplerState **ppSamplers)
{
	 mOrigContext1->PSGetSamplers(StartSlot, NumSamplers, ppSamplers);
}

STDMETHODIMP_(void) HackerContext::VSGetShader(THIS_
	/* [annotation] */
	__out  ID3D11VertexShader **ppVertexShader,
	/* [annotation] */
	__out_ecount_opt(*pNumClassInstances)  ID3D11ClassInstance **ppClassInstances,
	/* [annotation] */
	__inout_opt  UINT *pNumClassInstances)
{
	 mOrigContext1->VSGetShader(ppVertexShader, ppClassInstances, pNumClassInstances);

	// Todo: At GetShader, we need to return the original shader if it's been reloaded.
}

STDMETHODIMP_(void) HackerContext::PSGetConstantBuffers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	__out_ecount(NumBuffers)  ID3D11Buffer **ppConstantBuffers)
{
	 mOrigContext1->PSGetConstantBuffers(StartSlot, NumBuffers, ppConstantBuffers);
}

STDMETHODIMP_(void) HackerContext::IAGetInputLayout(THIS_
	/* [annotation] */
	__out  ID3D11InputLayout **ppInputLayout)
{
	 mOrigContext1->IAGetInputLayout(ppInputLayout);
}

STDMETHODIMP_(void) HackerContext::IAGetVertexBuffers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_IA_VERTEX_INPUT_RESOURCE_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	__out_ecount_opt(NumBuffers)  ID3D11Buffer **ppVertexBuffers,
	/* [annotation] */
	__out_ecount_opt(NumBuffers)  UINT *pStrides,
	/* [annotation] */
	__out_ecount_opt(NumBuffers)  UINT *pOffsets)
{
	 mOrigContext1->IAGetVertexBuffers(StartSlot, NumBuffers, ppVertexBuffers, pStrides, pOffsets);
}

STDMETHODIMP_(void) HackerContext::IAGetIndexBuffer(THIS_
	/* [annotation] */
	__out_opt  ID3D11Buffer **pIndexBuffer,
	/* [annotation] */
	__out_opt  DXGI_FORMAT *Format,
	/* [annotation] */
	__out_opt  UINT *Offset)
{
	 mOrigContext1->IAGetIndexBuffer(pIndexBuffer, Format, Offset);
}

STDMETHODIMP_(void) HackerContext::GSGetConstantBuffers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	__out_ecount(NumBuffers)  ID3D11Buffer **ppConstantBuffers)
{
	 mOrigContext1->GSGetConstantBuffers(StartSlot, NumBuffers, ppConstantBuffers);
}

STDMETHODIMP_(void) HackerContext::GSGetShader(THIS_
	/* [annotation] */
	__out  ID3D11GeometryShader **ppGeometryShader,
	/* [annotation] */
	__out_ecount_opt(*pNumClassInstances)  ID3D11ClassInstance **ppClassInstances,
	/* [annotation] */
	__inout_opt  UINT *pNumClassInstances)
{
	 mOrigContext1->GSGetShader(ppGeometryShader, ppClassInstances, pNumClassInstances);
}

STDMETHODIMP_(void) HackerContext::IAGetPrimitiveTopology(THIS_
	/* [annotation] */
	__out  D3D11_PRIMITIVE_TOPOLOGY *pTopology)
{
	 mOrigContext1->IAGetPrimitiveTopology(pTopology);
}

STDMETHODIMP_(void) HackerContext::VSGetShaderResources(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - StartSlot)  UINT NumViews,
	/* [annotation] */
	__out_ecount(NumViews)  ID3D11ShaderResourceView **ppShaderResourceViews)
{
	 mOrigContext1->VSGetShaderResources(StartSlot, NumViews, ppShaderResourceViews);
}

STDMETHODIMP_(void) HackerContext::VSGetSamplers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - StartSlot)  UINT NumSamplers,
	/* [annotation] */
	__out_ecount(NumSamplers)  ID3D11SamplerState **ppSamplers)
{
	 mOrigContext1->VSGetSamplers(StartSlot, NumSamplers, ppSamplers);
}

STDMETHODIMP_(void) HackerContext::GetPredication(THIS_
	/* [annotation] */
	__out_opt  ID3D11Predicate **ppPredicate,
	/* [annotation] */
	__out_opt  BOOL *pPredicateValue)
{
	 mOrigContext1->GetPredication(ppPredicate, pPredicateValue);
}

STDMETHODIMP_(void) HackerContext::GSGetShaderResources(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - StartSlot)  UINT NumViews,
	/* [annotation] */
	__out_ecount(NumViews)  ID3D11ShaderResourceView **ppShaderResourceViews)
{
	 mOrigContext1->GSGetShaderResources(StartSlot, NumViews, ppShaderResourceViews);
}

STDMETHODIMP_(void) HackerContext::GSGetSamplers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - StartSlot)  UINT NumSamplers,
	/* [annotation] */
	__out_ecount(NumSamplers)  ID3D11SamplerState **ppSamplers)
{
	 mOrigContext1->GSGetSamplers(StartSlot, NumSamplers, ppSamplers);
}

STDMETHODIMP_(void) HackerContext::OMGetRenderTargets(THIS_
	/* [annotation] */
	__in_range(0, D3D11_SIMULTANEOUS_RENDER_TARGET_COUNT)  UINT NumViews,
	/* [annotation] */
	__out_ecount_opt(NumViews)  ID3D11RenderTargetView **ppRenderTargetViews,
	/* [annotation] */
	__out_opt  ID3D11DepthStencilView **ppDepthStencilView)
{
	 mOrigContext1->OMGetRenderTargets(NumViews, ppRenderTargetViews, ppDepthStencilView);
}

STDMETHODIMP_(void) HackerContext::OMGetRenderTargetsAndUnorderedAccessViews(THIS_
	/* [annotation] */
	__in_range(0, D3D11_SIMULTANEOUS_RENDER_TARGET_COUNT)  UINT NumRTVs,
	/* [annotation] */
	__out_ecount_opt(NumRTVs)  ID3D11RenderTargetView **ppRenderTargetViews,
	/* [annotation] */
	__out_opt  ID3D11DepthStencilView **ppDepthStencilView,
	/* [annotation] */
	__in_range(0, D3D11_PS_CS_UAV_REGISTER_COUNT - 1)  UINT UAVStartSlot,
	/* [annotation] */
	__in_range(0, D3D11_PS_CS_UAV_REGISTER_COUNT - UAVStartSlot)  UINT NumUAVs,
	/* [annotation] */
	__out_ecount_opt(NumUAVs)  ID3D11UnorderedAccessView **ppUnorderedAccessViews)
{
	 mOrigContext1->OMGetRenderTargetsAndUnorderedAccessViews(NumRTVs, ppRenderTargetViews, ppDepthStencilView,
		UAVStartSlot, NumUAVs, ppUnorderedAccessViews);
}

STDMETHODIMP_(void) HackerContext::OMGetBlendState(THIS_
	/* [annotation] */
	__out_opt  ID3D11BlendState **ppBlendState,
	/* [annotation] */
	__out_opt  FLOAT BlendFactor[4],
	/* [annotation] */
	__out_opt  UINT *pSampleMask)
{
	 mOrigContext1->OMGetBlendState(ppBlendState, BlendFactor, pSampleMask);
}

STDMETHODIMP_(void) HackerContext::OMGetDepthStencilState(THIS_
	/* [annotation] */
	__out_opt  ID3D11DepthStencilState **ppDepthStencilState,
	/* [annotation] */
	__out_opt  UINT *pStencilRef)
{
	 mOrigContext1->OMGetDepthStencilState(ppDepthStencilState, pStencilRef);
}

STDMETHODIMP_(void) HackerContext::SOGetTargets(THIS_
	/* [annotation] */
	__in_range(0, D3D11_SO_BUFFER_SLOT_COUNT)  UINT NumBuffers,
	/* [annotation] */
	__out_ecount(NumBuffers)  ID3D11Buffer **ppSOTargets)
{
	 mOrigContext1->SOGetTargets(NumBuffers, ppSOTargets);
}

STDMETHODIMP_(void) HackerContext::RSGetState(THIS_
	/* [annotation] */
	__out  ID3D11RasterizerState **ppRasterizerState)
{
	 mOrigContext1->RSGetState(ppRasterizerState);
}

STDMETHODIMP_(void) HackerContext::RSGetViewports(THIS_
	/* [annotation] */
	__inout /*_range(0, D3D11_VIEWPORT_AND_SCISSORRECT_OBJECT_COUNT_PER_PIPELINE )*/   UINT *pNumViewports,
	/* [annotation] */
	__out_ecount_opt(*pNumViewports)  D3D11_VIEWPORT *pViewports)
{
	 mOrigContext1->RSGetViewports(pNumViewports, pViewports);
}

STDMETHODIMP_(void) HackerContext::RSGetScissorRects(THIS_
	/* [annotation] */
	__inout /*_range(0, D3D11_VIEWPORT_AND_SCISSORRECT_OBJECT_COUNT_PER_PIPELINE )*/   UINT *pNumRects,
	/* [annotation] */
	__out_ecount_opt(*pNumRects)  D3D11_RECT *pRects)
{
	 mOrigContext1->RSGetScissorRects(pNumRects, pRects);
}

STDMETHODIMP_(void) HackerContext::HSGetShaderResources(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - StartSlot)  UINT NumViews,
	/* [annotation] */
	__out_ecount(NumViews)  ID3D11ShaderResourceView **ppShaderResourceViews)
{
	 mOrigContext1->HSGetShaderResources(StartSlot, NumViews, ppShaderResourceViews);
}

STDMETHODIMP_(void) HackerContext::HSGetShader(THIS_
	/* [annotation] */
	__out  ID3D11HullShader **ppHullShader,
	/* [annotation] */
	__out_ecount_opt(*pNumClassInstances)  ID3D11ClassInstance **ppClassInstances,
	/* [annotation] */
	__inout_opt  UINT *pNumClassInstances)
{
	 mOrigContext1->HSGetShader(ppHullShader, ppClassInstances, pNumClassInstances);
}

STDMETHODIMP_(void) HackerContext::HSGetSamplers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - StartSlot)  UINT NumSamplers,
	/* [annotation] */
	__out_ecount(NumSamplers)  ID3D11SamplerState **ppSamplers)
{
	 mOrigContext1->HSGetSamplers(StartSlot, NumSamplers, ppSamplers);
}

STDMETHODIMP_(void) HackerContext::HSGetConstantBuffers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	__out_ecount(NumBuffers)  ID3D11Buffer **ppConstantBuffers)
{
	 mOrigContext1->HSGetConstantBuffers(StartSlot, NumBuffers, ppConstantBuffers);
}

STDMETHODIMP_(void) HackerContext::DSGetShaderResources(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - StartSlot)  UINT NumViews,
	/* [annotation] */
	__out_ecount(NumViews)  ID3D11ShaderResourceView **ppShaderResourceViews)
{
	 mOrigContext1->DSGetShaderResources(StartSlot, NumViews, ppShaderResourceViews);
}

STDMETHODIMP_(void) HackerContext::DSGetShader(THIS_
	/* [annotation] */
	__out  ID3D11DomainShader **ppDomainShader,
	/* [annotation] */
	__out_ecount_opt(*pNumClassInstances)  ID3D11ClassInstance **ppClassInstances,
	/* [annotation] */
	__inout_opt  UINT *pNumClassInstances)
{
	 mOrigContext1->DSGetShader(ppDomainShader, ppClassInstances, pNumClassInstances);
}

STDMETHODIMP_(void) HackerContext::DSGetSamplers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - StartSlot)  UINT NumSamplers,
	/* [annotation] */
	__out_ecount(NumSamplers)  ID3D11SamplerState **ppSamplers)
{
	 mOrigContext1->DSGetSamplers(StartSlot, NumSamplers, ppSamplers);
}

STDMETHODIMP_(void) HackerContext::DSGetConstantBuffers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	__out_ecount(NumBuffers)  ID3D11Buffer **ppConstantBuffers)
{
	 mOrigContext1->DSGetConstantBuffers(StartSlot, NumBuffers, ppConstantBuffers);
}

STDMETHODIMP_(void) HackerContext::CSGetShaderResources(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - StartSlot)  UINT NumViews,
	/* [annotation] */
	__out_ecount(NumViews)  ID3D11ShaderResourceView **ppShaderResourceViews)
{
	 mOrigContext1->CSGetShaderResources(StartSlot, NumViews, ppShaderResourceViews);
}

STDMETHODIMP_(void) HackerContext::CSGetUnorderedAccessViews(THIS_
	/* [annotation] */
	__in_range(0, D3D11_PS_CS_UAV_REGISTER_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_PS_CS_UAV_REGISTER_COUNT - StartSlot)  UINT NumUAVs,
	/* [annotation] */
	__out_ecount(NumUAVs)  ID3D11UnorderedAccessView **ppUnorderedAccessViews)
{
	 mOrigContext1->CSGetUnorderedAccessViews(StartSlot, NumUAVs, ppUnorderedAccessViews);
}

STDMETHODIMP_(void) HackerContext::CSGetShader(THIS_
	/* [annotation] */
	__out  ID3D11ComputeShader **ppComputeShader,
	/* [annotation] */
	__out_ecount_opt(*pNumClassInstances)  ID3D11ClassInstance **ppClassInstances,
	/* [annotation] */
	__inout_opt  UINT *pNumClassInstances)
{
	 mOrigContext1->CSGetShader(ppComputeShader, ppClassInstances, pNumClassInstances);
}

STDMETHODIMP_(void) HackerContext::CSGetSamplers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_SAMPLER_SLOT_COUNT - StartSlot)  UINT NumSamplers,
	/* [annotation] */
	__out_ecount(NumSamplers)  ID3D11SamplerState **ppSamplers)
{
	 mOrigContext1->CSGetSamplers(StartSlot, NumSamplers, ppSamplers);
}

STDMETHODIMP_(void) HackerContext::CSGetConstantBuffers(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	__out_ecount(NumBuffers)  ID3D11Buffer **ppConstantBuffers)
{
	 mOrigContext1->CSGetConstantBuffers(StartSlot, NumBuffers, ppConstantBuffers);
}

STDMETHODIMP_(void) HackerContext::ClearState(THIS)
{
	 mOrigContext1->ClearState();

	 memset(mCollectorCurrentCSSRV, 0, sizeof(mCollectorCurrentCSSRV));
	 memset(mCollectorCurrentCSUAV, 0, sizeof(mCollectorCurrentCSUAV));
	 memset(mCollectorCurrentCSCB, 0, sizeof(mCollectorCurrentCSCB));

	 // ClearState() will unbind StereoParams and IniParams, so we need to
	 // rebind them now:
	 Bind3DMigotoResources();
}

STDMETHODIMP_(void) HackerContext::Flush(THIS)
{
	 mOrigContext1->Flush();
}

STDMETHODIMP_(D3D11_DEVICE_CONTEXT_TYPE) HackerContext::GetType(THIS)
{
	return mOrigContext1->GetType();
}

STDMETHODIMP_(UINT) HackerContext::GetContextFlags(THIS)
{
	return mOrigContext1->GetContextFlags();
}

STDMETHODIMP HackerContext::FinishCommandList(THIS_
	BOOL RestoreDeferredContextState,
	/* [annotation] */
	__out_opt  ID3D11CommandList **ppCommandList)
{
	BOOL ret = mOrigContext1->FinishCommandList(RestoreDeferredContextState, ppCommandList);

	if (!RestoreDeferredContextState) {
		// This is equivalent to calling ClearState() afterwards, so we
		// need to rebind the 3DMigoto resources now. See also
		// ExecuteCommandList's RestoreContextState:
		memset(mCollectorCurrentCSSRV, 0, sizeof(mCollectorCurrentCSSRV));
		memset(mCollectorCurrentCSUAV, 0, sizeof(mCollectorCurrentCSUAV));
		memset(mCollectorCurrentCSCB, 0, sizeof(mCollectorCurrentCSCB));
		Bind3DMigotoResources();
	}

	return ret;
}


// -----------------------------------------------------------------------------------------------

template <void (__stdcall ID3D11DeviceContext::*OrigSetShaderResources)(THIS_
		UINT StartSlot,
		UINT NumViews,
		ID3D11ShaderResourceView *const *ppShaderResourceViews)>
void HackerContext::BindResources()
{
	if (!mHackerDevice) {
		LogInfo("  error querying device. Can't set INI parameters texture.\n");
		return;
	}

	// Set constants from ini file if they exist
	if (mHackerDevice->mIniResourceView && G->IniParamsReg >= 0) {
		LogDebug("  adding ini constants as texture to shader resources in slot %i.\n", G->IniParamsReg);

		(mOrigContext1->*OrigSetShaderResources)(G->IniParamsReg, 1, &mHackerDevice->mIniResourceView);
	}
}

void HackerContext::Bind3DMigotoResources()
{
	// Third generation of binding the stereo resources. We used to do this
	// in the SetShader calls, but that was problematic in certain games
	// like Akiba's Trip that would unbind all resources between then and
	// the following draw call. We then did this in the draw/dispatch
	// calls, which was very succesful, but cost a few percent CPU time
	// which can add up to a significant drop in framerate in CPU bound
	// games.
	//
	// Our new strategy is to bind them when the context is created, then
	// make sure that they stay bound in the SetShaderResource() calls. We
	// do this after the SetHackerDevice call because we need mHackerDevice
	BindResources<&ID3D11DeviceContext::VSSetShaderResources>();
	BindResources<&ID3D11DeviceContext::HSSetShaderResources>();
	BindResources<&ID3D11DeviceContext::DSSetShaderResources>();
	BindResources<&ID3D11DeviceContext::GSSetShaderResources>();
	BindResources<&ID3D11DeviceContext::PSSetShaderResources>();
	BindResources<&ID3D11DeviceContext::CSSetShaderResources>();
}

void HackerContext::InitIniParams()
{
	D3D11_MAPPED_SUBRESOURCE mappedResource;
	HRESULT hr;

	// Only the immediate context is allowed to perform [Constants]
	// initialisation, as otherwise creating a deferred context could
	// clobber any changes since then. The only exception I can think of is
	// if a deferred context is created before the immediate context, but
	// an immediate context will have to be created before the frame ends
	// to execute that deferred context, so the worst case is that a
	// deferred context may run for one frame without the constants command
	// list being run. This situation is unlikely, and even if it does
	// happen is unlikely to cause any issues in practice, so let's not try
	// to do anything heroic to deal with it.
	if (mOrigContext1->GetType() != D3D11_DEVICE_CONTEXT_IMMEDIATE) {
		LogInfo("BUG: InitIniParams called on a deferred context\n");
		DoubleBeepExit();
	}

	// The command list only changes ini params that are defined, but for
	// consistency we want all other ini params to be initialised as well:
	memset(G->iniParams.data(), 0, sizeof(DirectX::XMFLOAT4) * G->iniParams.size());

	// Update the IniParams resource on the GPU before executing the
	// [Constants] command list. This ensures that it does get updated,
	// even if the [Constants] command list doesn't initialise any IniParam
	// (to non-zero), and we do this first in case [Constants] runs any
	// custom shaders that may check IniParams. This is a bit wasteful
	// since in most cases we will update the resource twice in a row, and
	// the alternative is setting a flag to force update_params in the
	// [Constants] command list, but this is a cold path so a little extra
	// overhead won't matter and I don't want to forget about this if
	// further command list optimisations cause [Constants] to bail out
	// early and not consider update_params at all.
	if (mHackerDevice->mIniTexture) {
		hr = mOrigContext1->Map(mHackerDevice->mIniTexture, 0, D3D11_MAP_WRITE_DISCARD, 0, &mappedResource);
		if (SUCCEEDED(hr)) {
			memcpy(mappedResource.pData, G->iniParams.data(), sizeof(DirectX::XMFLOAT4) * G->iniParams.size());
			mOrigContext1->Unmap(mHackerDevice->mIniTexture, 0);
			Profiling::iniparams_updates++;
		} else {
			LogInfo("InitIniParams: Map failed\n");
		}
	}

	// The command list will take care of initialising any non-zero values:
	RunCommandList(mHackerDevice, this, &G->constants_command_list, NULL, false);
	// We don't consider persistent globals set in the [Constants] pre
	// command list as making the user config file dirty, because this
	// command list includes the user config file's [Constants] itself.
	// We clear only the low bit here, so that this may be overridden if
	// an invalid value is found that is scheduled to be removed:
	G->user_config_dirty &= ~1;
	RunCommandList(mHackerDevice, this, &G->post_constants_command_list, NULL, true);

	// Only want to run [Constants] on initial load and config reload. In
	// some games we see additional DirectX devices & contexts being
	// created (e.g. this happens in DOAXVV when displaying any news) and
	// we don't want to re-run Constants at that time since it may reset
	// variables and resources back to default.
	//
	// This may also happen in some game's init paths if they create some
	// throwaway devices (e.g. to probe the system's capabilities) or
	// potentially due to some overlays or other 3rd party tools. In most
	// of those cases running [Constants] once at launch still should be
	// the preferred option so that variables don't get reset unexpectedly,
	// though it is conceivable that in some cases we might want to reinit
	// custom resources, shaders, discard caches and re-run [Constants] at
	// that time. That could simplify cases where we create a custom
	// resource on one device and later need it on another (which we now do
	// through on-demand inter-device transfers - which has some
	// limitations), but I might wait until we have a proven need for that.
	G->constants_run = true;
}

// This function makes sure that the StereoParams and IniParams resources
// remain pinned whenever the game assigns shader resources:
template <void (__stdcall ID3D11DeviceContext::*OrigSetShaderResources)(THIS_
		UINT StartSlot,
		UINT NumViews,
		ID3D11ShaderResourceView *const *ppShaderResourceViews)>
void HackerContext::SetShaderResources(UINT StartSlot, UINT NumViews,
		ID3D11ShaderResourceView *const *ppShaderResourceViews)
{
	ID3D11ShaderResourceView **override_srvs = NULL;

	if (!mHackerDevice)
		return;

	if (mHackerDevice->mIniResourceView && G->IniParamsReg >= 0) {
		if (NumViews > G->IniParamsReg - StartSlot) {
			LogDebug("  Game attempted to unbind IniParams, pinning in slot %i\n", G->IniParamsReg);
			if (!override_srvs) {
				override_srvs = new ID3D11ShaderResourceView*[NumViews];
				memcpy(override_srvs, ppShaderResourceViews, sizeof(ID3D11ShaderResourceView*) * NumViews);
			}
			override_srvs[G->IniParamsReg - StartSlot] = mHackerDevice->mIniResourceView;
		}
	}

	if (override_srvs) {
		(mOrigContext1->*OrigSetShaderResources)(StartSlot, NumViews, override_srvs);
		delete [] override_srvs;
	} else {
		(mOrigContext1->*OrigSetShaderResources)(StartSlot, NumViews, ppShaderResourceViews);
	}
}

// The rest of these methods are all the primary code for the tool, Direct3D calls that we override
// in order to replace or modify shaders.

STDMETHODIMP_(void) HackerContext::VSSetShader(THIS_
	/* [annotation] */
	__in_opt ID3D11VertexShader *pVertexShader,
	/* [annotation] */
	__in_ecount_opt(NumClassInstances) ID3D11ClassInstance *const *ppClassInstances,
	UINT NumClassInstances)
{
	SetShader<ID3D11VertexShader, &ID3D11DeviceContext::VSSetShader>
		(pVertexShader, ppClassInstances, NumClassInstances,
		 &G->mVisitedVertexShaders,
		 G->mSelectedVertexShader,
		 &mCurrentVertexShader,
		 &mCurrentVertexShaderHandle);
}

STDMETHODIMP_(void) HackerContext::PSSetShaderResources(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - StartSlot)  UINT NumViews,
	/* [annotation] */
	__in_ecount(NumViews) ID3D11ShaderResourceView *const *ppShaderResourceViews)
{
	if (G->mFastTextureAutoRestoreDrawSlots && !G->mFastTextureOverrideDrawIndexed.empty())
		TrackFastShaderResourceRange(mFastCurrentPSSRV, StartSlot, NumViews, ppShaderResourceViews);
	else if (!G->mFastTextureMatchPSSlots.empty())
		TrackFastShaderResources(mFastCurrentPSSRV, &G->mFastTextureMatchPSSlots,
				StartSlot, NumViews, ppShaderResourceViews);
	SetShaderResources<&ID3D11DeviceContext::PSSetShaderResources>(StartSlot, NumViews, ppShaderResourceViews);
}

STDMETHODIMP_(void) HackerContext::PSSetShader(THIS_
	/* [annotation] */
	__in_opt ID3D11PixelShader *pPixelShader,
	/* [annotation] */
	__in_ecount_opt(NumClassInstances) ID3D11ClassInstance *const *ppClassInstances,
	UINT NumClassInstances)
{
	SetShader<ID3D11PixelShader, &ID3D11DeviceContext::PSSetShader>
		(pPixelShader, ppClassInstances, NumClassInstances,
		 &G->mVisitedPixelShaders,
		 G->mSelectedPixelShader,
		 &mCurrentPixelShader,
		 &mCurrentPixelShaderHandle);

	if (pPixelShader) {
		// Set custom depth texture.
		if (mHackerDevice->mZBufferResourceView)
		{
			LogDebug("  adding Z buffer to shader resources in slot 126.\n");

			mOrigContext1->PSSetShaderResources(126, 1, &mHackerDevice->mZBufferResourceView);
		}
	}
}

STDMETHODIMP_(void) HackerContext::DrawIndexed(THIS_
	/* [annotation] */
	__in  UINT IndexCount,
	/* [annotation] */
	__in  UINT StartIndexLocation,
	/* [annotation] */
	__in  INT BaseVertexLocation)
{
	DrawContext c(DrawCall::DrawIndexed, 0, IndexCount, 0, BaseVertexLocation, StartIndexLocation, 0, NULL, 0);
	BeforeDraw(c);

	if (!c.call_info.skip)
		 mOrigContext1->DrawIndexed(IndexCount, StartIndexLocation, BaseVertexLocation);
	AfterDraw(c);
}

STDMETHODIMP_(void) HackerContext::Draw(THIS_
	/* [annotation] */
	__in  UINT VertexCount,
	/* [annotation] */
	__in  UINT StartVertexLocation)
{
	DrawContext c(DrawCall::Draw, VertexCount, 0, 0, StartVertexLocation, 0, 0, NULL, 0);
	BeforeDraw(c);

	if (!c.call_info.skip)
		 mOrigContext1->Draw(VertexCount, StartVertexLocation);
	AfterDraw(c);
}

STDMETHODIMP_(void) HackerContext::IASetIndexBuffer(THIS_
	/* [annotation] */
	__in_opt ID3D11Buffer *pIndexBuffer,
	/* [annotation] */
	__in DXGI_FORMAT Format,
	/* [annotation] */
	__in  UINT Offset)
{
	mOrigContext1->IASetIndexBuffer(pIndexBuffer, Format, Offset);

	// Register hash of index buffer for browsing in Shader Hunting Mode.
	if (G->hunting == HUNTING_MODE_ENABLED) {
		if (pIndexBuffer) {
			mCurrentIndexBuffer = GetResourceHash(pIndexBuffer);
			// When hunting, save this hash as a visited index buffer to cycle through.
			RegisterVisitedIndexBuffer(mCurrentIndexBuffer);
		} else {
			mCurrentIndexBuffer = 0;
		}
	}

	// Store raw binding for current index buffer. Usage:
	// 1. For index buffer region hashes support in Shader Hunting Mode (to calculate region hash in BeforeDraw, with its draw context).
	// 2. For implicit index buffer tracking (to call IASetIndexBuffer in BeforeDraw of next draws without IB explicitly set).
	if (G->track_region_hashes || G->track_implicit_index_buffers || !G->mFastTextureOverrideDrawIndexed.empty()) {
		mCurrentIndexBufferBinding.buffer = pIndexBuffer;
		mCurrentIndexBufferBinding.format = Format;
		mCurrentIndexBufferBinding.offset = Offset;
		mCurrentIndexBufferBinding.is_explicit = true;
	}
}

STDMETHODIMP_(void) HackerContext::DrawIndexedInstanced(THIS_
	/* [annotation] */
	__in  UINT IndexCountPerInstance,
	/* [annotation] */
	__in  UINT InstanceCount,
	/* [annotation] */
	__in  UINT StartIndexLocation,
	/* [annotation] */
	__in  INT BaseVertexLocation,
	/* [annotation] */
	__in  UINT StartInstanceLocation)
{
	DrawContext c(DrawCall::DrawIndexedInstanced, 0, IndexCountPerInstance, InstanceCount, BaseVertexLocation, StartIndexLocation, StartInstanceLocation, NULL, 0);
	BeforeDraw(c);

	if (!c.call_info.skip)
		mOrigContext1->DrawIndexedInstanced(IndexCountPerInstance, InstanceCount, StartIndexLocation,
		BaseVertexLocation, StartInstanceLocation);
	AfterDraw(c);
}

STDMETHODIMP_(void) HackerContext::DrawInstanced(THIS_
	/* [annotation] */
	__in  UINT VertexCountPerInstance,
	/* [annotation] */
	__in  UINT InstanceCount,
	/* [annotation] */
	__in  UINT StartVertexLocation,
	/* [annotation] */
	__in  UINT StartInstanceLocation)
{
	DrawContext c(DrawCall::DrawInstanced, VertexCountPerInstance, 0, InstanceCount, StartVertexLocation, 0, StartInstanceLocation, NULL, 0);
	BeforeDraw(c);

	if (!c.call_info.skip)
		mOrigContext1->DrawInstanced(VertexCountPerInstance, InstanceCount, StartVertexLocation, StartInstanceLocation);
	AfterDraw(c);
}

STDMETHODIMP_(void) HackerContext::VSSetShaderResources(THIS_
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	__in_range(0, D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT - StartSlot)  UINT NumViews,
	/* [annotation] */
	__in_ecount(NumViews) ID3D11ShaderResourceView *const *ppShaderResourceViews)
{
	if (G->mFastTextureAutoRestoreDrawSlots && !G->mFastTextureOverrideDrawIndexed.empty())
		TrackFastShaderResourceRange(mFastCurrentVSSRV, StartSlot, NumViews, ppShaderResourceViews);
	else if (!G->mFastTextureMatchVSSlots.empty())
		TrackFastShaderResources(mFastCurrentVSSRV, &G->mFastTextureMatchVSSlots,
				StartSlot, NumViews, ppShaderResourceViews);
	SetShaderResources<&ID3D11DeviceContext::VSSetShaderResources>(StartSlot, NumViews, ppShaderResourceViews);
}

STDMETHODIMP_(void) HackerContext::OMSetRenderTargets(THIS_
	/* [annotation] */
	__in_range(0, D3D11_SIMULTANEOUS_RENDER_TARGET_COUNT)  UINT NumViews,
	/* [annotation] */
	__in_ecount_opt(NumViews) ID3D11RenderTargetView *const *ppRenderTargetViews,
	/* [annotation] */
	__in_opt ID3D11DepthStencilView *pDepthStencilView)
{
	Profiling::State profiling_state;

	if (G->hunting == HUNTING_MODE_ENABLED) {
		EnterCriticalSectionPretty(&G->mCriticalSection);
			mCurrentRenderTargets.clear();
			mCurrentDepthTarget = NULL;
			mCurrentPSNumUAVs = 0;
		LeaveCriticalSection(&G->mCriticalSection);

		if (G->DumpUsage) {
			if (Profiling::mode == Profiling::Mode::SUMMARY)
				Profiling::start(&profiling_state);

			if (ppRenderTargetViews) {
				for (UINT i = 0; i < NumViews; ++i) {
					if (!ppRenderTargetViews[i])
						continue;
					RecordRenderTargetInfo(ppRenderTargetViews[i], i);
				}
			}

			RecordDepthStencil(pDepthStencilView);

			if (Profiling::mode == Profiling::Mode::SUMMARY)
				Profiling::end(&profiling_state, &Profiling::stat_overhead);
		}
	}

	mOrigContext1->OMSetRenderTargets(NumViews, ppRenderTargetViews, pDepthStencilView);
}

STDMETHODIMP_(void) HackerContext::OMSetRenderTargetsAndUnorderedAccessViews(THIS_
	/* [annotation] */
	__in  UINT NumRTVs,
	/* [annotation] */
	__in_ecount_opt(NumRTVs) ID3D11RenderTargetView *const *ppRenderTargetViews,
	/* [annotation] */
	__in_opt ID3D11DepthStencilView *pDepthStencilView,
	/* [annotation] */
	__in_range(0, D3D11_PS_CS_UAV_REGISTER_COUNT - 1)  UINT UAVStartSlot,
	/* [annotation] */
	__in  UINT NumUAVs,
	/* [annotation] */
	__in_ecount_opt(NumUAVs) ID3D11UnorderedAccessView *const *ppUnorderedAccessViews,
	/* [annotation] */
	__in_ecount_opt(NumUAVs)  const UINT *pUAVInitialCounts)
{
	Profiling::State profiling_state;

	if (G->hunting == HUNTING_MODE_ENABLED) {
		EnterCriticalSectionPretty(&G->mCriticalSection);

		if (NumRTVs != D3D11_KEEP_RENDER_TARGETS_AND_DEPTH_STENCIL) {
			mCurrentRenderTargets.clear();
			mCurrentDepthTarget = NULL;
			if (G->DumpUsage) {
				if (Profiling::mode == Profiling::Mode::SUMMARY)
					Profiling::start(&profiling_state);

				if (ppRenderTargetViews) {
					for (UINT i = 0; i < NumRTVs; ++i) {
						if (ppRenderTargetViews[i])
							RecordRenderTargetInfo(ppRenderTargetViews[i], i);
					}
				}
				RecordDepthStencil(pDepthStencilView);

				if (Profiling::mode == Profiling::Mode::SUMMARY)
					Profiling::end(&profiling_state, &Profiling::stat_overhead);
			}
		}

		if (NumUAVs != D3D11_KEEP_UNORDERED_ACCESS_VIEWS) {
			mCurrentPSUAVStartSlot = UAVStartSlot;
			mCurrentPSNumUAVs = NumUAVs;
			// TODO: Record UAV stats
		}

		LeaveCriticalSection(&G->mCriticalSection);
	}

	mOrigContext1->OMSetRenderTargetsAndUnorderedAccessViews(NumRTVs, ppRenderTargetViews, pDepthStencilView,
		UAVStartSlot, NumUAVs, ppUnorderedAccessViews, pUAVInitialCounts);
}

STDMETHODIMP_(void) HackerContext::DrawAuto(THIS)
{
	DrawContext c(DrawCall::DrawAuto, 0, 0, 0, 0, 0, 0, NULL, 0);
	BeforeDraw(c);

	if (!c.call_info.skip)
		mOrigContext1->DrawAuto();
	AfterDraw(c);
}

STDMETHODIMP_(void) HackerContext::DrawIndexedInstancedIndirect(THIS_
	/* [annotation] */
	__in  ID3D11Buffer *pBufferForArgs,
	/* [annotation] */
	__in  UINT AlignedByteOffsetForArgs)
{
	DrawContext c(DrawCall::DrawIndexedInstancedIndirect, 0, 0, 0, 0, 0, 0, &pBufferForArgs, AlignedByteOffsetForArgs);
	BeforeDraw(c);

	if (!c.call_info.skip)
		mOrigContext1->DrawIndexedInstancedIndirect(pBufferForArgs, AlignedByteOffsetForArgs);
	AfterDraw(c);
}

STDMETHODIMP_(void) HackerContext::DrawInstancedIndirect(THIS_
	/* [annotation] */
	__in  ID3D11Buffer *pBufferForArgs,
	/* [annotation] */
	__in  UINT AlignedByteOffsetForArgs)
{
	DrawContext c(DrawCall::DrawInstancedIndirect, 0, 0, 0, 0, 0, 0, &pBufferForArgs, AlignedByteOffsetForArgs);
	BeforeDraw(c);

	if (!c.call_info.skip)
		mOrigContext1->DrawInstancedIndirect(pBufferForArgs, AlignedByteOffsetForArgs);
	AfterDraw(c);
}

STDMETHODIMP_(void) HackerContext::ClearRenderTargetView(THIS_
	/* [annotation] */
	__in  ID3D11RenderTargetView *pRenderTargetView,
	/* [annotation] */
	__in  const FLOAT ColorRGBA[4])
{
	RunViewCommandList(mHackerDevice, this, &G->clear_rtv_command_list, pRenderTargetView, false);
	mOrigContext1->ClearRenderTargetView(pRenderTargetView, ColorRGBA);
	RunViewCommandList(mHackerDevice, this, &G->post_clear_rtv_command_list, pRenderTargetView, true);
}


// -----------------------------------------------------------------------------
// Sort of HackerContext1
//	Requires Win7 Platform Update

// Hierarchy:
//  HackerContext <- ID3D11DeviceContext1 <- ID3D11DeviceContext <- ID3D11DeviceChild <- IUnknown


void STDMETHODCALLTYPE HackerContext::CopySubresourceRegion1(
	/* [annotation] */
	_In_  ID3D11Resource *pDstResource,
	/* [annotation] */
	_In_  UINT DstSubresource,
	/* [annotation] */
	_In_  UINT DstX,
	/* [annotation] */
	_In_  UINT DstY,
	/* [annotation] */
	_In_  UINT DstZ,
	/* [annotation] */
	_In_  ID3D11Resource *pSrcResource,
	/* [annotation] */
	_In_  UINT SrcSubresource,
	/* [annotation] */
	_In_opt_  const D3D11_BOX *pSrcBox,
	/* [annotation] */
	_In_  UINT CopyFlags)
{
	if (G->track_region_hashes) {
		ClearResourceRegionHashCache(pDstResource);
	}
	mOrigContext1->CopySubresourceRegion1(pDstResource, DstSubresource, DstX, DstY, DstZ, pSrcResource, SrcSubresource, pSrcBox, CopyFlags);
	InvalidateCollectorConstantBufferCache(pDstResource);
}

void STDMETHODCALLTYPE HackerContext::UpdateSubresource1(
	/* [annotation] */
	_In_  ID3D11Resource *pDstResource,
	/* [annotation] */
	_In_  UINT DstSubresource,
	/* [annotation] */
	_In_opt_  const D3D11_BOX *pDstBox,
	/* [annotation] */
	_In_  const void *pSrcData,
	/* [annotation] */
	_In_  UINT SrcRowPitch,
	/* [annotation] */
	_In_  UINT SrcDepthPitch,
	/* [annotation] */
	_In_  UINT CopyFlags)
{
	if (G->track_region_hashes) {
		ClearResourceRegionHashCache(pDstResource);
	}

	mOrigContext1->UpdateSubresource1(pDstResource, DstSubresource, pDstBox, pSrcData, SrcRowPitch, SrcDepthPitch, CopyFlags);

	if (DstSubresource == 0)
		UpdateCollectorConstantBufferCache(pDstResource, pDstBox, pSrcData);

	// TODO: Track resource hash updates
}


void STDMETHODCALLTYPE HackerContext::DiscardResource(
	/* [annotation] */
	_In_  ID3D11Resource *pResource)
{
	if (G->track_region_hashes) {
		ClearResourceRegionHashCache(pResource);
	}
	mOrigContext1->DiscardResource(pResource);
	InvalidateCollectorConstantBufferCache(pResource);
}

void STDMETHODCALLTYPE HackerContext::DiscardView(
	/* [annotation] */
	_In_  ID3D11View *pResourceView)
{
	mOrigContext1->DiscardView(pResourceView);
}


void STDMETHODCALLTYPE HackerContext::VSSetConstantBuffers1(
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	_In_reads_opt_(NumBuffers)  ID3D11Buffer *const *ppConstantBuffers,
	/* [annotation] */
	_In_reads_opt_(NumBuffers)  const UINT *pFirstConstant,
	/* [annotation] */
	_In_reads_opt_(NumBuffers)  const UINT *pNumConstants)
{
	mOrigContext1->VSSetConstantBuffers1(StartSlot, NumBuffers, ppConstantBuffers, pFirstConstant, pNumConstants);
}


void STDMETHODCALLTYPE HackerContext::HSSetConstantBuffers1(
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	_In_reads_opt_(NumBuffers)  ID3D11Buffer *const *ppConstantBuffers,
	/* [annotation] */
	_In_reads_opt_(NumBuffers)  const UINT *pFirstConstant,
	/* [annotation] */
	_In_reads_opt_(NumBuffers)  const UINT *pNumConstants)
{
	mOrigContext1->HSSetConstantBuffers1(StartSlot, NumBuffers, ppConstantBuffers, pFirstConstant, pNumConstants);
}


void STDMETHODCALLTYPE HackerContext::DSSetConstantBuffers1(
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	_In_reads_opt_(NumBuffers)  ID3D11Buffer *const *ppConstantBuffers,
	/* [annotation] */
	_In_reads_opt_(NumBuffers)  const UINT *pFirstConstant,
	/* [annotation] */
	_In_reads_opt_(NumBuffers)  const UINT *pNumConstants)
{
	mOrigContext1->DSSetConstantBuffers1(StartSlot, NumBuffers, ppConstantBuffers, pFirstConstant, pNumConstants);
}



void STDMETHODCALLTYPE HackerContext::GSSetConstantBuffers1(
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	_In_reads_opt_(NumBuffers)  ID3D11Buffer *const *ppConstantBuffers,
	/* [annotation] */
	_In_reads_opt_(NumBuffers)  const UINT *pFirstConstant,
	/* [annotation] */
	_In_reads_opt_(NumBuffers)  const UINT *pNumConstants)
{
	mOrigContext1->GSSetConstantBuffers1(StartSlot, NumBuffers, ppConstantBuffers, pFirstConstant, pNumConstants);
}



void STDMETHODCALLTYPE HackerContext::PSSetConstantBuffers1(
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	_In_reads_opt_(NumBuffers)  ID3D11Buffer *const *ppConstantBuffers,
	/* [annotation] */
	_In_reads_opt_(NumBuffers)  const UINT *pFirstConstant,
	/* [annotation] */
	_In_reads_opt_(NumBuffers)  const UINT *pNumConstants)
{
	mOrigContext1->PSSetConstantBuffers1(StartSlot, NumBuffers, ppConstantBuffers, pFirstConstant, pNumConstants);
}



void STDMETHODCALLTYPE HackerContext::CSSetConstantBuffers1(
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	_In_reads_opt_(NumBuffers)  ID3D11Buffer *const *ppConstantBuffers,
	/* [annotation] */
	_In_reads_opt_(NumBuffers)  const UINT *pFirstConstant,
	/* [annotation] */
	_In_reads_opt_(NumBuffers)  const UINT *pNumConstants)
{
	mOrigContext1->CSSetConstantBuffers1(StartSlot, NumBuffers, ppConstantBuffers, pFirstConstant, pNumConstants);
}



void STDMETHODCALLTYPE HackerContext::VSGetConstantBuffers1(
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	_Out_writes_opt_(NumBuffers)  ID3D11Buffer **ppConstantBuffers,
	/* [annotation] */
	_Out_writes_opt_(NumBuffers)  UINT *pFirstConstant,
	/* [annotation] */
	_Out_writes_opt_(NumBuffers)  UINT *pNumConstants)
{
	mOrigContext1->VSGetConstantBuffers1(StartSlot, NumBuffers, ppConstantBuffers, pFirstConstant, pNumConstants);
}



void STDMETHODCALLTYPE HackerContext::HSGetConstantBuffers1(
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	_Out_writes_opt_(NumBuffers)  ID3D11Buffer **ppConstantBuffers,
	/* [annotation] */
	_Out_writes_opt_(NumBuffers)  UINT *pFirstConstant,
	/* [annotation] */
	_Out_writes_opt_(NumBuffers)  UINT *pNumConstants)
{
	mOrigContext1->HSGetConstantBuffers1(StartSlot, NumBuffers, ppConstantBuffers, pFirstConstant, pNumConstants);
}



void STDMETHODCALLTYPE HackerContext::DSGetConstantBuffers1(
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	_Out_writes_opt_(NumBuffers)  ID3D11Buffer **ppConstantBuffers,
	/* [annotation] */
	_Out_writes_opt_(NumBuffers)  UINT *pFirstConstant,
	/* [annotation] */
	_Out_writes_opt_(NumBuffers)  UINT *pNumConstants)
{
	mOrigContext1->DSGetConstantBuffers1(StartSlot, NumBuffers, ppConstantBuffers, pFirstConstant, pNumConstants);
}


void STDMETHODCALLTYPE HackerContext::GSGetConstantBuffers1(
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	_Out_writes_opt_(NumBuffers)  ID3D11Buffer **ppConstantBuffers,
	/* [annotation] */
	_Out_writes_opt_(NumBuffers)  UINT *pFirstConstant,
	/* [annotation] */
	_Out_writes_opt_(NumBuffers)  UINT *pNumConstants)
{
	mOrigContext1->GSGetConstantBuffers1(StartSlot, NumBuffers, ppConstantBuffers, pFirstConstant, pNumConstants);
}


void STDMETHODCALLTYPE HackerContext::PSGetConstantBuffers1(
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	_Out_writes_opt_(NumBuffers)  ID3D11Buffer **ppConstantBuffers,
	/* [annotation] */
	_Out_writes_opt_(NumBuffers)  UINT *pFirstConstant,
	/* [annotation] */
	_Out_writes_opt_(NumBuffers)  UINT *pNumConstants)
{
	mOrigContext1->PSGetConstantBuffers1(StartSlot, NumBuffers, ppConstantBuffers, pFirstConstant, pNumConstants);
}


void STDMETHODCALLTYPE HackerContext::CSGetConstantBuffers1(
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - 1)  UINT StartSlot,
	/* [annotation] */
	_In_range_(0, D3D11_COMMONSHADER_CONSTANT_BUFFER_API_SLOT_COUNT - StartSlot)  UINT NumBuffers,
	/* [annotation] */
	_Out_writes_opt_(NumBuffers)  ID3D11Buffer **ppConstantBuffers,
	/* [annotation] */
	_Out_writes_opt_(NumBuffers)  UINT *pFirstConstant,
	/* [annotation] */
	_Out_writes_opt_(NumBuffers)  UINT *pNumConstants)
{
	mOrigContext1->CSGetConstantBuffers1(StartSlot, NumBuffers, ppConstantBuffers, pFirstConstant, pNumConstants);
}


void STDMETHODCALLTYPE HackerContext::SwapDeviceContextState(
	/* [annotation] */
	_In_  ID3DDeviceContextState *pState,
	/* [annotation] */
	_Out_opt_  ID3DDeviceContextState **ppPreviousState)
{
	mOrigContext1->SwapDeviceContextState(pState, ppPreviousState);

	// If a game or overlay creates separate context state objects we won't
	// have had a chance to bind the 3DMigoto resources when it was
	// first created, so do so now:
	Bind3DMigotoResources();
}


void STDMETHODCALLTYPE HackerContext::ClearView(
	/* [annotation] */
	_In_  ID3D11View *pView,
	/* [annotation] */
	_In_  const FLOAT Color[4],
	/* [annotation] */
	_In_reads_opt_(NumRects)  const D3D11_RECT *pRect,
	UINT NumRects)
{
	// TODO: Add a command list here, but we probably actualy want to call
	// the existing RTV / DSV / UAV clear command lists instead for
	// compatibility with engines that might use this if the feature level
	// is high enough, and the others if it is not.
	mOrigContext1->ClearView(pView, Color, pRect, NumRects);
}


void STDMETHODCALLTYPE HackerContext::DiscardView1(
	/* [annotation] */
	_In_  ID3D11View *pResourceView,
	/* [annotation] */
	_In_reads_opt_(NumRects)  const D3D11_RECT *pRects,
	UINT NumRects)
{
	mOrigContext1->DiscardView1(pResourceView, pRects, NumRects);
}
