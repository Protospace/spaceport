import React, { useState, useEffect, useRef } from 'react';
import { Table } from 'semantic-ui-react';
import { Link } from 'react-router-dom';

export const randomString = () => Math.random().toString(36).substr(2, 10);

export const apiUrl = window.location.port ?
	'http://' + window.location.hostname + ':8000'
:
	window.location.protocol + '//api.' + window.location.hostname;
export const staticUrl = window.location.port ?
	'http://' + window.location.hostname + ':8000/static'
:
	window.location.protocol + '//static.' + window.location.hostname;

export const DISPLAY_TIMEZONE = process.env.REACT_APP_DISPLAY_TIMEZONE || 'America/Edmonton';

export const isAdmin = (user) => user.is_staff || user.member.is_director || user.member.is_staff;
export const isInstructor = (user) => isAdmin(user) || user.member.is_instructor;

export const getInstructor = (x) => {
	if (x.course === 413 || x.course === 317 || x.course === 273 || x.course === 478) {
		return 'Protospace';
	} else {
		return <Link to={'/members/'+x.instructor_id}>{x.instructor_name}</Link>;
	}
};

export const getInstructorDiscourseLink = (x) => {
	if (x.course === 413 || x.course === 317 || x.course === 273 || x.course === 478) {
		return false;
	} else if (!x.instructor_discourse) {
		return false;
	} else {
		return `https://forum.protospace.ca/new-message?username=${x.instructor_discourse}&title=${encodeURI(x.course_data.name)}%20class`;
	}
};

export const getDiscourseLink = (x) => {
	if (!x.discourse_username) {
		return false;
	} else {
		return `https://forum.protospace.ca/new-message?username=${x.discourse_username}`;
	}
};


export const statusColor = {
	'Prepaid': 'green',
	'Current': 'green',
	'Due': 'yellow',
	'Overdue': 'red',
	'Former Member': 'black',
	'Paused Member': 'black',
	'Expired Member': 'black',
};

export const BasicTable = (props) => (
	<Table collapsing padded unstackable basic='very'>
		{props.children}
	</Table>
);

export const requester = (route, method, token, data, signal=null) => {
	let options = {headers: {}, signal: signal};
	let url = '';

	if (token) {
		options.headers.Authorization = 'Token ' + token;
	}

	if (method === 'GET') {
		// pass
	} else if (['POST', 'PUT', 'PATCH'].includes(method)) {
		const formData = new FormData();
		if (typeof data === 'object' && data !== null) {
			Object.keys(data).forEach(key =>
				formData.append(key, data[key] === null ? '' : data[key])
			);
		}

		options = {
			...options,
			method: method,
			body: formData,
		};
	} else if (method === 'DELETE') {
		options = {
			...options,
			method: method,
		};
	} else {
		throw new Error('Method not supported');
	}

	const customError = (data) => {
		const error = new Error(JSON.stringify(data));
		error.data = data;
		return error;
	}

	if (route.startsWith('http')) {
		url = route;
	} else {
		url = apiUrl + route;
	}

	return fetch(url, options)
	.then(response => {
		if (!response.ok) {
			throw customError(response);
		}

		if (method === 'DELETE') {
			return {};
		}

		const contentType = response.headers.get('content-type');
		if (contentType && contentType.indexOf('application/json') !== -1) {
			return response.json();
		} else {
			return response;
		}
	})
	.catch(error => {
		const code = error.data ? error.data.status : null;
		if (code === 413) {
			throw customError({non_field_errors: ['File too big']});
		} else if (code >= 400 && code < 500) {
			return error.data.json()
			.then(result => {
				if (result.detail === 'Invalid token.') {
					localStorage.clear();
					window.location = '/';
				}
				throw customError(result);
			});
		} else if (code >= 500 && code < 600) {
			throw customError({non_field_errors: ['Server Error']});
		} else if (error.message === 'The operation was aborted. ') {
			throw error;
		} else {
			throw customError({non_field_errors: ['Network Error']});
		}
	});
}

export const openAuthenticatedFile = (event, route, token) => {
	event.preventDefault();
	const fileWindow = window.open('', '_blank');
	if (!fileWindow) {
		window.alert('Allow pop-ups to view this file.');
		return;
	}
	fileWindow.opener = null;

	requester(route, 'GET', token)
	.then(response => response.blob())
	.then(blob => {
		const fileUrl = URL.createObjectURL(blob);
		fileWindow.location.href = fileUrl;
		window.setTimeout(() => URL.revokeObjectURL(fileUrl), 60000);
	})
	.catch(error => {
		console.log(error);
		fileWindow.close();
	});
};

export function AuthenticatedMemberPhoto(props) {
	const {
		memberId,
		photoName,
		photoSize,
		token,
		alt = '',
		fallback = '/nophoto.png',
		loading = 'lazy',
		...imageProps
	} = props;
	const [photoUrl, setPhotoUrl] = useState(fallback);
	const [shouldLoad, setShouldLoad] = useState(loading !== 'lazy');
	const imageRef = useRef(null);

	useEffect(() => {
		if (loading !== 'lazy') {
			setShouldLoad(true);
			return;
		}

		const image = imageRef.current;
		if (!image || !('IntersectionObserver' in window)) {
			setShouldLoad(true);
			return;
		}

		const observer = new IntersectionObserver(entries => {
			if (entries.some(entry => entry.isIntersecting)) {
				setShouldLoad(true);
				observer.disconnect();
			}
		}, { rootMargin: '200px' });
		observer.observe(image);
		return () => observer.disconnect();
	}, [memberId, loading]);

	useEffect(() => {
		let active = true;
		let objectUrl;
		setPhotoUrl(fallback);

		if (!shouldLoad || !memberId || !photoName || !token) {
			return () => { active = false; };
		}

		requester(`/members/${memberId}/photo/?size=${photoSize}`, 'GET', token)
		.then(response => response.blob())
		.then(blob => {
			objectUrl = URL.createObjectURL(blob);
			if (active) {
				setPhotoUrl(objectUrl);
			} else {
				URL.revokeObjectURL(objectUrl);
			}
		})
		.catch(error => {
			if (active) console.log(error);
		});

		return () => {
			active = false;
			if (objectUrl) URL.revokeObjectURL(objectUrl);
		};
	}, [memberId, photoName, photoSize, token, shouldLoad, fallback]);

	return (
		<img
			{...imageProps}
			ref={imageRef}
			src={photoUrl}
			alt={alt}
			loading={loading}
		/>
	);
}

// from: https://usehooks.com/useWindowSize/
export function useWindowSize() {
	const [windowSize, setWindowSize] = useState({
		width: undefined,
		height: undefined,
	});

	useEffect(() => {
		function handleResize() {
			setWindowSize({
				width: window.innerWidth,
				height: window.innerHeight,
			});
		}
		window.addEventListener('resize', handleResize);
		handleResize();
		return () => window.removeEventListener('resize', handleResize);
	}, []);

	return windowSize;
}

export const useIsMobile = () => {
	const {width} = useWindowSize();
	return width <= 767;
}
